"""Runs the walk-forward backtest of the confirmation engine on the configured universe.

    python -m app.backtest_runner 1d      (or 15m)

Results are written to data/backtests/confluence_<timeframe>.json and served at /api/backtest.
"""

import asyncio
import json
import logging
import sys

import httpx

from app.analysis import indicators as ta
from app.analysis.backtest import ROUND_TRIP_COST, metrics, walk_forward
from app.analysis.confluence import DEFAULT_CONFIG, STRATEGY_VERSION, align_regime, confluence_frame, swing_levels
from app.config import Settings, get_settings
from app.market_session import now_ist
from app.providers.base import drop_incomplete
from app.service import MarketService

log = logging.getLogger(__name__)
LOOKBACK_DAYS = {"1d": 2200, "1h": 365, "15m": 365}


def result_path(settings: Settings, timeframe: str):
    return settings.data_dir / "backtests" / f"confluence_{timeframe}.json"


async def run_backtest(service: MarketService, timeframe: str, progress=lambda msg: None) -> dict:
    if timeframe not in LOOKBACK_DAYS:
        raise ValueError(f"backtest supports {sorted(LOOKBACK_DAYS)}")
    instruments, _ = await service.universe()
    progress("Loading NIFTY 50 / India VIX history for the market regime")
    regime = await service.regime(lookback_days=LOOKBACK_DAYS["1d"] + 400)
    datasets, levels = [], {}
    for n, inst in enumerate(instruments, 1):
        progress(f"Loading {inst.symbol} ({n}/{len(instruments)})")
        candles = drop_incomplete(
            await service.provider.candles(inst, timeframe, lookback_days=LOOKBACK_DAYS[timeframe]), timeframe, now_ist()
        )
        df = ta.to_frame(candles)
        if len(df) < 300:
            continue
        ind = ta.compute(df, intraday=timeframe != "1d")
        levels[id(df)] = swing_levels(df["high"], df["low"], df["close"], DEFAULT_CONFIG.resistance_lookback)
        datasets.append((inst.symbol, df, ind, align_regime(df.index, regime)))

    progress(f"Running walk-forward on {len(datasets)} stocks")

    def build(df, ind, reg, cfg):
        return confluence_frame(df, ind, reg, timeframe, cfg, levels=levels[id(df)])

    wf = await asyncio.to_thread(walk_forward, datasets, timeframe, build)
    oos = wf.get("oos_trades", [])
    equity, total = [], 0.0
    for t in oos:
        total += t["pnl_pct"]
        equity.append({"time": t["exit_time"], "equity_pct": round(total, 2)})
    by_symbol = {}
    for t in oos:
        by_symbol.setdefault(t["symbol"], []).append(t)
    starts = [df.index[0] for _, df, _, _ in datasets]
    ends = [df.index[-1] for _, df, _, _ in datasets]
    result = {
        "strategy": STRATEGY_VERSION,
        "timeframe": timeframe,
        "generated_at": now_ist().isoformat(),
        "source": service.provider.name,
        "universe": [s for s, *_ in datasets],
        "period": [min(starts).isoformat(), max(ends).isoformat()] if datasets else None,
        "cost_round_trip_pct": ROUND_TRIP_COST[timeframe],
        "default_config": DEFAULT_CONFIG.as_dict(),
        "walk_forward": {k: v for k, v in wf.items() if k != "oos_trades"},
        "per_symbol": {s: metrics(tr) for s, tr in sorted(by_symbol.items())},
        "equity_curve": equity,
        "recent_trades": oos[-50:],
        "caveats": [
            "Universe is today's configured stock list, so results carry survivorship bias.",
            "Equal position size per trade; trades on different stocks can overlap in time.",
            "News sentiment is unavailable and scored neutral (5/10) throughout.",
            f"Costs assumed at {ROUND_TRIP_COST[timeframe]}% per round trip including slippage; actual costs vary by broker.",
            "Daily SELL signals are not traded (no overnight shorts in the cash market)." if timeframe == "1d"
            else "Intraday trades are squared off at the session close.",
        ],
    }
    path = result_path(service.settings, timeframe)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, default=str))
    progress("Done")
    return result


async def _main(timeframe: str) -> None:
    from app.cache import MemoryCache
    from app.providers.upstox import UpstoxProvider
    from app.token_store import TokenStore

    s = get_settings()
    async with httpx.AsyncClient(timeout=60) as http:
        provider = UpstoxProvider(s, http, TokenStore(s.data_dir / ".upstox_token.json"), MemoryCache())
        res = await run_backtest(MarketService(provider, s), timeframe, progress=lambda m: print(" ", m, flush=True))
    wf = res["walk_forward"]
    print(json.dumps({k: wf[k] for k in ("out_of_sample", "out_of_sample_by_side", "default_params_same_period", "in_sample_default_full_period")}, indent=1))
    for f in wf["folds"]:
        print(f["fold"], f["test_window"][0][:10], "->", f["test_window"][1][:10], f["chosen_params"], f["test"]["count"], f["test"]["expectancy_pct"])


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(_main(sys.argv[1] if len(sys.argv) > 1 else "1d"))
