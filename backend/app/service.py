"""Orchestrates provider data, indicators and signals for the API layer."""

import asyncio
import logging
from datetime import date, datetime

import pandas as pd

from app.analysis import indicators as ta
from app.analysis.backtest import strategy_history
from app.analysis.confluence import BUY_LABELS, SELL_LABELS, align_regime, confluence_frame, regime_frame
from app.analysis.live_signal import build_signal
from app.config import Settings
from app.market_session import now_ist, session_state
from app.models import Instrument, Quote, Timeframe
from app.providers.base import MarketDataProvider, ProviderError, drop_incomplete

log = logging.getLogger(__name__)

CHART_SERIES = ("ema20", "ema50", "ema200", "bb_upper", "bb_lower", "vwap")
SNAPSHOT_FIELDS = (
    "ema9", "ema20", "ema50", "ema200", "rsi14", "macd", "macd_signal", "macd_hist", "atr14",
    "bb_upper", "bb_mid", "bb_lower", "adx14", "plus_di", "minus_di", "vwap", "rel_volume", "roc10",
)


class MarketService:
    def __init__(self, provider: MarketDataProvider, settings: Settings) -> None:
        self.provider = provider
        self.settings = settings
        self._universe: tuple[date, list[Instrument], list[str]] | None = None
        self._indices: tuple[date, list[Instrument], list[str]] | None = None
        self._quote_lock = asyncio.Lock()
        self._last_quotes: dict[str, Quote] = {}
        self._all: tuple[date, dict[str, Instrument]] | None = None
        self._market: tuple[datetime, dict] | None = None
        self._market_lock = asyncio.Lock()
        self._regime: dict[tuple, pd.DataFrame] = {}
        self._regime_lock = asyncio.Lock()

    async def universe(self) -> tuple[list[Instrument], list[str]]:
        today = now_ist().date()
        if not self._universe or self._universe[0] != today:
            resolved, missing = await self.provider.resolve_equities(self.settings.universe_symbols)
            self._universe = (today, resolved, missing)
        return self._universe[1], self._universe[2]

    async def indices(self) -> tuple[list[Instrument], list[str]]:
        today = now_ist().date()
        if not self._indices or self._indices[0] != today:
            resolved, missing = await self.provider.resolve_indices()
            self._indices = (today, resolved, missing)
        return self._indices[1], self._indices[2]

    async def all_equities(self) -> dict[str, Instrument]:
        today = now_ist().date()
        if not self._all or self._all[0] != today:
            self._all = (today, {i.symbol: i for i in await self.provider.all_equities()})
        return self._all[1]

    async def instrument(self, symbol: str) -> Instrument | None:
        """Universe stocks first; any other listed equity can still be charted."""
        instruments, _ = await self.universe()
        sym = symbol.upper()
        found = next((i for i in instruments if i.symbol == sym), None)
        return found or (await self.all_equities()).get(sym)

    async def market_snapshot(self) -> dict:
        """Live quotes for every listed equity, refreshed at most every 30s (5 min when closed)."""
        async with self._market_lock:
            ttl = 30 if session_state() == "open" else 300
            if self._market and (now_ist() - self._market[0]).total_seconds() < ttl:
                return self._market[1]
            equities = list((await self.all_equities()).values())
            quotes = await self.provider.quotes(equities)
            rows = []
            for inst in equities:
                q = quotes.get(inst.instrument_key)
                if q is None:
                    continue
                vol = q.volume or 0
                rows.append({
                    "symbol": inst.symbol, "name": inst.name, "price": q.last_price,
                    "change": q.change, "change_pct": round(q.change_pct, 2) if q.change_pct is not None else None,
                    "open": q.open, "high": q.high, "low": q.low, "prev_close": q.prev_close,
                    "volume": vol, "value_cr": round(q.last_price * vol / 1e7, 2), "freshness": q.freshness,
                })
            moved = [r for r in rows if r["change_pct"] is not None]
            snap = {
                "generated_at": now_ist().isoformat(),
                "session": session_state(),
                "source": self.provider.name,
                "listed": len(equities),
                "quoted": len(rows),
                "advancing": sum(r["change_pct"] > 0 for r in moved),
                "declining": sum(r["change_pct"] < 0 for r in moved),
                "unchanged": sum(r["change_pct"] == 0 for r in moved),
                "rows": rows,
            }
            self._market = (now_ist(), snap)
            return snap

    async def refresh_quotes(self) -> dict[str, Quote]:
        """One upstream call for universe + indices, shared by REST and WebSocket clients."""
        async with self._quote_lock:
            fresh_enough = self._last_quotes and all(
                (now_ist() - q.fetched_at).total_seconds() < 2 for q in self._last_quotes.values()
            )
            if fresh_enough:
                return self._last_quotes
            equities, _ = await self.universe()
            idx, _ = await self.indices()
            self._last_quotes = await self.provider.quotes(equities + idx)
            return self._last_quotes

    def cached_quote(self, key: str) -> Quote | None:
        return self._last_quotes.get(key)

    async def regime(self, lookback_days: int | None = None) -> pd.DataFrame:
        """Daily NIFTY 50 (+ India VIX) market regime, cached per day."""
        key = (now_ist().date(), lookback_days)
        async with self._regime_lock:
            if key in self._regime:
                return self._regime[key]
            idx, _ = await self.indices()
            nifty = next((i for i in idx if i.symbol == "NIFTY 50"), None)
            if nifty is None:
                return pd.DataFrame()
            now = now_ist()
            nd = ta.to_frame(drop_incomplete(await self.provider.candles(nifty, "1d", lookback_days=lookback_days), "1d", now))
            vix = await self.provider.resolve_vix()
            vd = ta.to_frame(drop_incomplete(await self.provider.candles(vix, "1d", lookback_days=lookback_days), "1d", now)) if vix else None
            reg = regime_frame(nd, vd)
            self._regime = {k: v for k, v in self._regime.items() if k[0] == key[0]}
            self._regime[key] = reg
            return reg

    async def regime_summary(self) -> dict:
        reg = await self.regime()
        if reg.empty:
            return {"status": "unavailable"}
        last = reg.iloc[-1]
        return {
            "status": "ok",
            "regime": last["regime"],
            "score_b": round(float(last["regime_b"]), 2),
            "nifty_close": round(float(last["nifty_close"]), 2),
            "nifty_ema50": round(float(last["nifty_ema50"]), 2),
            "nifty_ema200": round(float(last["nifty_ema200"]), 2),
            "vix": None if pd.isna(last["vix"]) else round(float(last["vix"]), 2),
            "high_vix": bool(last["high_vix"]),
            "as_of": last.name.isoformat(),
        }

    async def analyse(self, inst: Instrument, timeframe: Timeframe, with_series: bool) -> dict:
        all_candles = await self.provider.candles(inst, timeframe, include_partial=True)
        # Signals use completed candles only; the forming one is returned separately for live charts.
        candles = drop_incomplete(all_candles, timeframe, now_ist())
        forming = all_candles[-1] if len(all_candles) > len(candles) else None
        df = ta.to_frame(candles)
        quote = self.cached_quote(inst.instrument_key)
        freshness = quote.freshness if quote else None
        if df.empty:
            sig = build_signal(df, df, df, timeframe, now_ist(), freshness)
            return {"signal": sig, "snapshot": {}, "candles": [], "series": {}}
        ind = ta.compute(df, intraday=timeframe != "1d")
        frame = confluence_frame(df, ind, align_regime(df.index, await self.regime()), timeframe)
        sig = build_signal(df, ind, frame, timeframe, now_ist(), freshness)
        last = ind.iloc[-1]
        result = {
            "signal": sig,
            "snapshot": {k: ta.clean(last.get(k)) for k in SNAPSHOT_FIELDS},
            "last_close": float(df["close"].iloc[-1]),
            "history": strategy_history(df, frame, timeframe, with_markers=with_series),
        }
        # A BUY/SELL on the latest candle that the live signal rejects (NO TRADE) is not an active trade.
        hist = result["history"]
        ot = hist.get("open_trade")
        if ot and sig["status"] == "no_trade" and ot["entry_time"] == sig.get("last_candle_time"):
            hist["open_trade"] = None
            hist["skipped_entry"] = {"side": ot["side"], "time": ot["entry_time"], "reasons": sig["no_trade_reasons"]}
        if with_series:
            result["candles"] = [c.model_dump(mode="json") for c in candles]
            result["forming_candle"] = forming.model_dump(mode="json") if forming else None
            result["series"] = {
                name: [
                    {"time": t.isoformat(), "value": ta.clean(val)}
                    for t, val in ind[name].items()
                    if ta.clean(val) is not None
                ]
                for name in CHART_SERIES
            }
            result["oscillators"] = {
                name: [{"time": t.isoformat(), "value": ta.clean(val)} for t, val in ind[name].items() if ta.clean(val) is not None]
                for name in ("rsi14", "macd", "macd_signal", "macd_hist")
            }
        return result

    async def scan(self, timeframe: Timeframe) -> dict:
        instruments, missing = await self.universe()
        quotes_error = None
        try:
            await self.refresh_quotes()
        except ProviderError as exc:
            if exc.http_status == 401:
                raise
            quotes_error = exc.message

        sem = asyncio.Semaphore(4)

        async def one(inst: Instrument) -> dict:
            row = {"instrument": inst.model_dump(), "quote": None, "analysis": None, "error": None}
            q = self.cached_quote(inst.instrument_key)
            row["quote"] = q.model_dump(mode="json") if q else None
            try:
                async with sem:
                    row["analysis"] = await self.analyse(inst, timeframe, with_series=False)
            except ProviderError as exc:
                if exc.http_status == 401:
                    raise
                row["error"] = exc.message
            except Exception as exc:  # keep one bad instrument from failing the scan
                log.exception("analysis failed for %s", inst.symbol)
                row["error"] = f"Analysis failed: {exc.__class__.__name__}"
            return row

        rows = await asyncio.gather(*(one(i) for i in instruments))

        counts = {"STRONG BUY": 0, "BUY": 0, "WATCH": 0, "HOLD": 0, "SELL": 0, "STRONG SELL": 0, "no_trade": 0, "actionable": 0, "unavailable": 0}
        sectors: dict[str, list[float]] = {}
        for r in rows:
            a = r["analysis"]
            if not a or a["signal"]["score"] is None:
                counts["unavailable"] += 1
                continue
            counts[a["signal"]["signal"]] += 1
            if a["signal"]["status"] == "no_trade":
                counts["no_trade"] += 1
            if a["signal"].get("actionable"):
                counts["actionable"] += 1
            sec = r["instrument"].get("sector") or "Other"
            sectors.setdefault(sec, []).append(a["signal"]["score"])

        return {
            "timeframe": timeframe,
            "generated_at": now_ist().isoformat(),
            "source": self.provider.name,
            "scanned": len(instruments),
            "unresolved_symbols": missing,
            "quotes_error": quotes_error,
            "counts": counts,
            "sector_strength": sorted(
                ({"sector": s, "avg_score": round(sum(v) / len(v), 1), "count": len(v)} for s, v in sectors.items()),
                key=lambda x: -x["avg_score"],
            ),
            "rows": rows,
        }

    async def today(self, limit: int = 5) -> dict:
        """Today's actionable setups from the confirmation engine (daily), with the 15-minute view.

        Upside = daily BUY/STRONG BUY that passes every NO TRADE gate; downside = daily SELL/STRONG SELL
        that passes (avoid / exit longs). Directional signals blocked by a gate are listed separately.
        """
        daily, intraday = await self.scan("1d"), await self.scan("15m")
        intra = {r["instrument"]["symbol"]: r.get("analysis") for r in intraday["rows"]}
        upside, downside, blocked = [], [], []
        for r in daily["rows"]:
            a = r["analysis"]
            if not a or a["signal"]["score"] is None:
                continue
            sig = a["signal"]
            ia = intra.get(r["instrument"]["symbol"])
            hist = a["history"]
            long_side = sig["signal"] in BUY_LABELS
            side = "buy" if long_side else "sell"
            base_up = hist["base_rate_up_pct"]
            item = {
                "instrument": r["instrument"],
                "quote": r["quote"],
                "last_close": a.get("last_close"),
                "daily_signal": sig["signal"],
                "daily_score": sig["score"],
                "intraday_signal": ia["signal"]["signal"] if ia else None,
                "intraday_score": ia["signal"]["score"] if ia else None,
                "combined_score": sig["score"],
                "factors": sig["factors"],
                "no_trade_reasons": sig["no_trade_reasons"],
                "scenario": sig["scenario"],
                "risks": sig["risks"],
                "track_record": {
                    **hist[side],
                    "horizon_label": hist["horizon_label"],
                    "base_rate_pct": base_up if side == "buy" or base_up is None else round(100 - base_up, 1),
                },
                "trades": hist["trades"]["buy"],
            }
            if sig.get("actionable") and long_side:
                upside.append(item)
            elif sig.get("actionable") and sig["signal"] in SELL_LABELS:
                downside.append(item)
            elif sig["signal"] in BUY_LABELS + SELL_LABELS:
                blocked.append(item)
        upside.sort(key=lambda x: -x["daily_score"])
        downside.sort(key=lambda x: x["daily_score"])
        blocked.sort(key=lambda x: -abs(x["daily_score"] - 50))
        return {
            "generated_at": now_ist().isoformat(),
            "source": self.provider.name,
            "session": daily.get("session"),
            "considered": daily["scanned"],
            "regime": await self.regime_summary(),
            "upside": upside[:limit],
            "downside": downside[:limit],
            "blocked": blocked[:limit],
            "method": "Multi-Factor Confirmation Engine on daily candles: only BUY/SELL signals that pass every NO TRADE gate are listed.",
        }
