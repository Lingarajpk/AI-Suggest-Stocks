"""Trade simulation, performance metrics and walk-forward evaluation for the confluence strategy.

Trade rules (identical for the live chart, alerts and backtests):
  * entry at the close of the candle where a BUY (or, intraday only, SELL) first becomes actionable
  * stop 1.5 x ATR; half the position books at target 1 (2R) and the stop moves to entry;
    the rest exits at target 2 (3R), at the (moved) stop, or when the score falls back to HOLD
  * intraday positions are squared off on the session's last candle
  * daily SELL signals are "avoid / exit" only: short positions cannot be carried overnight in
    the Indian cash market, so they are not simulated
Results are net of an assumed round-trip cost (brokerage, taxes, slippage).
"""

import math
from datetime import time

import numpy as np
import pandas as pd

from app.analysis.confluence import BUY_LABELS, DEFAULT_CONFIG, SELL_LABELS, StrategyConfig, gate_reasons

# Assumed round-trip cost in %, including slippage. Delivery carries STT on both legs.
ROUND_TRIP_COST = {"1d": 0.30, "1h": 0.13, "15m": 0.13, "1m": 0.13}
LAST_BAR_START = {"1m": time(15, 29), "15m": time(15, 15), "1h": time(15, 15)}
HORIZON = {"1m": (15, "15 minutes"), "15m": (8, "2 hours"), "1h": (7, "about 1 trading day"), "1d": (5, "5 trading days")}
COOLDOWN_BARS = 3
# Stock-only strength (trend+momentum+volume+breakout, % of 70 pts) shown as a blocked counter-market setup.
STRONG_STOCK = 80

EXIT_TEXT = {
    "stop": "stop-loss hit",
    "breakeven": "price returned to entry after target 1 — rest closed at break-even",
    "target": "target 2 reached",
    "signal": "confirmation score fell back to HOLD — strategy no longer supports the trade",
    "eod": "intraday position squared off at the session close",
}


def simulate(df: pd.DataFrame, frame: pd.DataFrame, timeframe: str, cfg: StrategyConfig = DEFAULT_CONFIG,
             allow_short: bool | None = None) -> tuple[list[dict], dict | None]:
    allow_short = timeframe != "1d" if allow_short is None else allow_short
    cost = ROUND_TRIP_COST.get(timeframe, 0.13)
    o_close, o_high, o_low = df["close"].to_numpy(), df["high"].to_numpy(), df["low"].to_numpy()
    total, atr = frame["total"].to_numpy(), frame["atr"].to_numpy()
    buy_ok, sell_ok = frame["actionable_buy"].to_numpy(), frame["actionable_sell"].to_numpy()
    idx = df.index
    last_bar = LAST_BAR_START.get(timeframe)
    eod = np.array([t.time() >= last_bar for t in idx]) if last_bar else np.zeros(len(idx), bool)

    trades: list[dict] = []
    pos: dict | None = None
    cooldown_until = -1

    def finish(i: int, price: float, reason: str) -> None:
        d = pos["d"]
        leg2 = d * (price / pos["entry_price"] - 1) * 100
        gross = 0.5 * pos["leg1"] + 0.5 * leg2 if pos["half_booked"] else leg2
        if reason == "stop" and pos["half_booked"]:
            reason = "breakeven"
        trades.append({
            "side": "buy" if d > 0 else "sell",
            "entry_time": idx[pos["i"]].isoformat(),
            "entry_price": round(pos["entry_price"], 2),
            "entry_score": pos["score"],
            "stop": round(pos["initial_stop"], 2),
            "target": round(pos["t1"], 2),
            "target2": round(pos["t2"], 2),
            "exit_time": idx[i].isoformat(),
            "exit_price": round(float(price), 2),
            "reason": reason,
            "reason_text": EXIT_TEXT[reason],
            "half_booked": pos["half_booked"],
            "gross_pnl_pct": round(float(gross), 2),
            "pnl_pct": round(float(gross - cost), 2),
            "bars_held": i - pos["i"],
        })

    for i in range(len(df)):
        if pos is not None and i > pos["i"]:
            d = pos["d"]
            done = False
            hit_stop = o_low[i] <= pos["stop"] if d > 0 else o_high[i] >= pos["stop"]
            if hit_stop:
                finish(i, pos["stop"], "stop"); done = True
            else:
                if not pos["half_booked"] and (o_high[i] >= pos["t1"] if d > 0 else o_low[i] <= pos["t1"]):
                    pos["half_booked"] = True
                    pos["leg1"] = d * (pos["t1"] / pos["entry_price"] - 1) * 100
                    pos["stop"] = pos["entry_price"]
                if pos["half_booked"] and (o_high[i] >= pos["t2"] if d > 0 else o_low[i] <= pos["t2"]):
                    finish(i, pos["t2"], "target"); done = True
                elif (d > 0 and total[i] < cfg.hold) or (d < 0 and total[i] > cfg.watch):
                    finish(i, o_close[i], "signal"); done = True
                elif eod[i]:
                    finish(i, o_close[i], "eod"); done = True
            if done:
                pos = None
                cooldown_until = i + COOLDOWN_BARS

        if pos is None and i > cooldown_until and not eod[i] and not math.isnan(atr[i]) and atr[i] > 0:
            fresh_buy = buy_ok[i] and not (i > 0 and buy_ok[i - 1])
            fresh_sell = allow_short and sell_ok[i] and not (i > 0 and sell_ok[i - 1])
            if fresh_buy or fresh_sell:
                d = 1 if fresh_buy else -1
                R = cfg.stop_atr * atr[i]
                e = float(o_close[i])
                pos = {
                    "i": i, "d": d, "entry_price": e, "score": float(total[i]),
                    "stop": e - d * R, "initial_stop": e - d * R,
                    "t1": e + d * cfg.target1_r * R, "t2": e + d * cfg.target2_r * R,
                    "half_booked": False, "leg1": 0.0,
                }

    open_trade = None
    if pos is not None:
        last = len(df) - 1
        d = pos["d"]
        unreal = d * (o_close[last] / pos["entry_price"] - 1) * 100
        gross = 0.5 * pos["leg1"] + 0.5 * unreal if pos["half_booked"] else unreal
        warnings = []
        if (d > 0 and total[last] < cfg.watch) or (d < 0 and total[last] > cfg.hold):
            warnings.append(f"confirmation score weakened to {total[last]:.0f}/100")
        if last > 0 and ((d > 0 and total[last] < total[last - 1] - 5) or (d < 0 and total[last] > total[last - 1] + 5)):
            warnings.append("score dropping fast")
        open_trade = {
            "side": "buy" if d > 0 else "sell",
            "entry_time": idx[pos["i"]].isoformat(),
            "entry_price": round(pos["entry_price"], 2),
            "entry_score": pos["score"],
            "stop": round(pos["stop"], 2),
            "target": round(pos["t1"], 2),
            "target2": round(pos["t2"], 2),
            "half_booked": pos["half_booked"],
            "breakeven": pos["half_booked"],
            "bars_held": last - pos["i"],
            "last_close": round(float(o_close[last]), 2),
            "pnl_pct": round(float(gross), 2),
            "status": "weakening" if warnings else "holding",
            "warnings": warnings,
        }
    return trades, open_trade


def metrics(trades: list[dict]) -> dict:
    """Net-of-cost performance: equal position size, trades taken in exit-time order."""
    if not trades:
        return {"count": 0, "wins": 0, "win_rate": None, "avg_pnl_pct": None, "avg_win_pct": None, "avg_loss_pct": None,
                "profit_factor": None, "expectancy_pct": None, "total_pnl_pct": None, "max_drawdown_pct": None, "avg_bars": None}
    pnl = np.array([t["pnl_pct"] for t in sorted(trades, key=lambda t: t["exit_time"])], dtype=float)
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    equity = np.cumsum(pnl)
    drawdown = equity - np.maximum.accumulate(np.concatenate([[0.0], equity]))[1:]
    gross_loss = -losses.sum()
    return {
        "count": int(len(pnl)),
        "wins": int(len(wins)),
        "win_rate": round(100 * len(wins) / len(pnl), 1),
        "avg_pnl_pct": round(float(pnl.mean()), 3),
        "avg_win_pct": round(float(wins.mean()), 2) if len(wins) else None,
        "avg_loss_pct": round(float(losses.mean()), 2) if len(losses) else None,
        "profit_factor": round(float(wins.sum() / gross_loss), 2) if gross_loss > 0 else None,
        "expectancy_pct": round(float(pnl.mean()), 3),
        "total_pnl_pct": round(float(pnl.sum()), 2),
        "max_drawdown_pct": round(float(drawdown.min()), 2),
        "avg_bars": round(float(np.mean([t["bars_held"] for t in trades])), 1),
    }


def strategy_history(df: pd.DataFrame, frame: pd.DataFrame, timeframe: str, with_markers: bool,
                     cfg: StrategyConfig = DEFAULT_CONFIG) -> dict:
    """Signal points, their forward-return track record and simulated trades for one chart."""
    buy_ok, sell_ok = frame["actionable_buy"], frame["actionable_sell"]
    buy = buy_ok & ~buy_ok.shift(fill_value=False)
    sell = sell_ok & ~sell_ok.shift(fill_value=False)
    h, h_label = HORIZON[timeframe]
    close = df["close"]
    fwd = (close.shift(-h) / close - 1) * 100

    def fstats(mask: pd.Series, d: int) -> dict:
        r = fwd[mask].dropna()
        if r.empty:
            return {"count": 0, "wins": 0, "win_rate": None, "avg_return_pct": None}
        w = int((r * d > 0).sum())
        return {"count": int(len(r)), "wins": w, "win_rate": round(100 * w / len(r), 1), "avg_return_pct": round(float(r.mean()), 2)}

    valid = frame["total"].notna() & ~frame["gate_data"]
    base = fwd[valid].dropna()
    trades, open_trade = simulate(df, frame, timeframe, cfg)
    events = df.index[buy | sell]
    last = events[-1] if len(events) else None
    out = {
        "strategy": "confluence_v1",
        "horizon_bars": h,
        "horizon_label": h_label,
        "buy": fstats(buy, 1),
        "sell": fstats(sell, -1),
        "base_rate_up_pct": round(100 * float((base > 0).mean()), 1) if len(base) else None,
        "period_start": df.index[0].isoformat() if len(df) else None,
        "period_end": df.index[-1].isoformat() if len(df) else None,
        "notes": "In-sample on the displayed history. Trade results are net of an assumed "
                 f"{ROUND_TRIP_COST.get(timeframe, 0.13)}% round-trip cost. Past results do not guarantee future results.",
        "trades": {
            "buy": metrics([t for t in trades if t["side"] == "buy"]),
            "sell": metrics([t for t in trades if t["side"] == "sell"]),
            "rules": "Entry on the confirmed candle close. Stop 1.5×ATR; half booked at target 1 (2R) with the stop moved to entry; "
                     "rest at target 2 (3R), the stop, or when the score falls to HOLD. Intraday trades close by the session end; "
                     f"daily SELL = avoid/exit (no overnight shorts). Net of {ROUND_TRIP_COST.get(timeframe, 0.13)}% costs.",
            "shorts_simulated": timeframe != "1d",
        },
        "open_trade": open_trade,
        "latest_exit": trades[-1] if trades else None,
        "latest_marker": (
            {"time": last.isoformat(), "side": "buy" if buy[last] else "sell", "price": round(float(close[last]), 2),
             "score": float(frame["total"][last])}
            if last is not None else None
        ),
    }
    if with_markers:
        # BUY/SELL setups the NO TRADE gates rejected: shown faded so users can see why no trade appeared.
        labels = frame["label"]
        # Strong stock breaking out against the market: never reaches BUY/SELL because the regime
        # factor scores 0, but users should see the setup and why it isn't traded.
        counter_buy = (frame["regime"] != "BULLISH") & (frame["stock_strength"] >= STRONG_STOCK) & (frame["breakout"] == "UP")
        counter_sell = (frame["regime"] != "BEARISH") & (frame["stock_strength"] <= 100 - STRONG_STOCK) & (frame["breakout"] == "DOWN")
        buy_lbl = labels.isin(BUY_LABELS) | counter_buy
        sell_lbl = labels.isin(SELL_LABELS) | counter_sell
        new_buy = buy_lbl & ~buy_lbl.shift(fill_value=False) & ~buy_ok
        new_sell = sell_lbl & ~sell_lbl.shift(fill_value=False) & ~sell_ok

        def reasons(t) -> list[str]:
            row = frame.loc[t]
            r = gate_reasons(row, cfg) if row["label"] in BUY_LABELS + SELL_LABELS else []
            if not r:
                side = "BUY" if new_buy[t] else "SELL"
                r = [f"Stock is strong on its own (strength {row['stock_strength']:.0f}/100, {'breakout' if side == 'BUY' else 'breakdown'}) "
                     f"but the market regime is {row['regime']} — {side}s against the market are blocked "
                     "(the backtested exception did not improve results)"]
            return r

        out["blocked_markers"] = [
            {"time": t.isoformat(), "side": "buy" if new_buy[t] else "sell", "score": float(frame["total"][t]), "reasons": reasons(t)}
            for t in df.index[new_buy | new_sell]
        ]
        out["exits"] = trades
        out["markers"] = [
            {
                "time": t.isoformat(),
                "side": "buy" if buy[t] else "sell",
                "price": round(float(close[t]), 2),
                "score": float(frame["total"][t]),
                "forward_return_pct": None if math.isnan(fwd[t]) else round(float(fwd[t]), 2),
                "outcome": None if math.isnan(fwd[t]) else ("win" if (fwd[t] > 0) == bool(buy[t]) else "loss"),
            }
            for t in events
        ]
    return out


# ---------------------------------------------------------------------------------------
# Walk-forward evaluation
# ---------------------------------------------------------------------------------------
PARAM_GRID = [
    {"buy": b, "rvol_strong": r, "adx_min": a}
    for b in (65, 70, 75)
    for r in (1.2, 1.5, 2.0)
    for a in (18, 20, 25)
]


def walk_forward(datasets: list[tuple[str, pd.DataFrame, pd.DataFrame, pd.DataFrame]], timeframe: str, build_frame,
                 folds: int = 4, min_train_trades: int = 20, base_cfg: StrategyConfig = DEFAULT_CONFIG) -> dict:
    """Expanding-window walk-forward.

    datasets: (symbol, candles df, indicators, aligned regime). build_frame(df, ind, regime, cfg) -> frame.
    The timeline is split into `folds + 1` equal parts. For each fold k (1..folds), the parameter set
    with the best net expectancy on all trades *entered before* fold k is locked and its trades
    *entered inside* fold k are collected as out-of-sample results.
    """
    all_times = sorted({t for _, df, _, _ in datasets for t in df.index})
    if len(all_times) < 50:
        return {"error": "not enough history for walk-forward"}
    edges = [all_times[int(len(all_times) * k / (folds + 1))] for k in range(folds + 2 - 1)] + [all_times[-1]]

    # Simulate every parameter set once over the full period; windows then filter by entry time.
    by_params: list[list[dict]] = []
    for params in PARAM_GRID:
        cfg = base_cfg.with_params(**params)
        trades = []
        for sym, df, ind, reg in datasets:
            tr, _ = simulate(df, build_frame(df, ind, reg, cfg), timeframe, cfg)
            trades += [{**t, "symbol": sym} for t in tr]
        by_params.append(trades)
    default_idx = next(i for i, p in enumerate(PARAM_GRID) if p == {"buy": 70, "rvol_strong": 1.5, "adx_min": 20})

    def window(trades, start, end):
        s, e = start.isoformat(), end.isoformat()
        return [t for t in trades if s <= t["entry_time"] < e]

    fold_rows, oos_trades, oos_default = [], [], []
    for k in range(1, folds + 1):
        train_end, test_start, test_end = edges[k], edges[k], edges[k + 1]
        best_i, best_exp = default_idx, -1e9
        for i, trades in enumerate(by_params):
            tr = window(trades, all_times[0], train_end)
            if len(tr) >= min_train_trades:
                exp = float(np.mean([t["pnl_pct"] for t in tr]))
                if exp > best_exp:
                    best_i, best_exp = i, exp
        test = window(by_params[best_i], test_start, test_end)
        oos_trades += test
        oos_default += window(by_params[default_idx], test_start, test_end)
        fold_rows.append({
            "fold": k,
            "train_window": [all_times[0].isoformat(), train_end.isoformat()],
            "test_window": [test_start.isoformat(), test_end.isoformat()],
            "chosen_params": PARAM_GRID[best_i],
            "train_expectancy_pct": round(best_exp, 3) if best_exp > -1e9 else None,
            "test": metrics(test),
        })

    return {
        "folds": fold_rows,
        "out_of_sample": metrics(oos_trades),
        "out_of_sample_by_side": {
            "buy": metrics([t for t in oos_trades if t["side"] == "buy"]),
            "sell": metrics([t for t in oos_trades if t["side"] == "sell"]),
        },
        "default_params_same_period": metrics(oos_default),
        "in_sample_default_full_period": metrics(by_params[default_idx]),
        "param_grid": PARAM_GRID,
        "oos_trades": sorted(oos_trades, key=lambda t: t["exit_time"]),
    }
