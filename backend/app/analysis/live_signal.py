"""Live recommendation for the latest completed candle, from the confluence frame."""

from datetime import datetime, timedelta

import pandas as pd

from app.analysis.confluence import BUY_LABELS, DEFAULT_CONFIG, MAX_POINTS, SELL_LABELS, STRATEGY_VERSION, StrategyConfig, gate_reasons
from app.analysis.indicators import clean

MIN_BARS = 60
MAX_HISTORY_AGE = {"1m": timedelta(days=4), "15m": timedelta(days=4), "1h": timedelta(days=4), "1d": timedelta(days=6)}
FACTOR_NAMES = {
    "regime": "Market regime", "trend": "Stock trend", "momentum": "Momentum",
    "volume": "Volume", "breakout": "Breakout / S&R", "news": "AI / news sentiment",
}


def _f(v, d=2):
    v = clean(v)
    return "—" if v is None else f"{v:,.{d}f}"


def _factor_details(df: pd.DataFrame, ind: pd.DataFrame, row: pd.Series, timeframe: str) -> dict[str, str]:
    i = ind.iloc[-1]
    close = float(df["close"].iloc[-1])
    vix = clean(row["vix"])
    regime = f"NIFTY 50 {row['regime'].lower()}" + (f"; India VIX {vix:.1f}" + (" (high — longs damped)" if row["high_vix"] else "") if vix else "")

    pos = [f"{'above' if close > i[k] else 'below'} EMA{k[3:]}" for k in ("ema20", "ema50", "ema200") if clean(i[k]) is not None]
    st = row["structure"]
    structure = {1.0: "higher highs & higher lows", -1.0: "lower highs & lower lows"}.get(st, "no clear swing structure")
    trend = f"Price {', '.join(pos)}; {structure}"

    macd_rel = "above" if clean(i["macd"]) is not None and i["macd"] > i["macd_signal"] else "below"
    momentum = (f"RSI {_f(i['rsi14'], 1)}, MACD {macd_rel} signal, ADX {_f(i['adx14'], 1)}"
                f" (+DI {_f(i['plus_di'], 1)} / −DI {_f(i['minus_di'], 1)})" + ("; weak ADX halves this factor" if row["adx_weak"] else ""))

    rv = clean(row["rvol"])
    volume = "No volume data (index)" if rv is None else f"RVOL {rv:.2f}× the 20-bar average"

    if row["breakout"] == "UP":
        breakout = f"Closed above the {DEFAULT_CONFIG.breakout_lookback}-bar high ₹{_f(row['prior_high'])}"
    elif row["breakout"] == "DOWN":
        breakout = f"Closed below the {DEFAULT_CONFIG.breakout_lookback}-bar low ₹{_f(row['prior_low'])}"
    else:
        breakout = f"Inside the {DEFAULT_CONFIG.breakout_lookback}-bar range ₹{_f(row['prior_low'])}–₹{_f(row['prior_high'])}"
    if timeframe != "1d" and clean(i["vwap"]) is not None:
        breakout += f"; {'above' if close > i['vwap'] else 'below'} VWAP ₹{_f(i['vwap'])}"

    return {
        "regime": regime, "trend": trend, "momentum": momentum, "volume": volume, "breakout": breakout,
        "news": "No licensed news feed configured — counted as neutral 5/10 (never invented)",
    }


def build_signal(df: pd.DataFrame, ind: pd.DataFrame, frame: pd.DataFrame, timeframe: str, now: datetime,
                 quote_freshness: str | None, cfg: StrategyConfig = DEFAULT_CONFIG) -> dict:
    if df.empty or frame.empty:
        return {"status": "no_trade", "signal": None, "score": None, "actionable": False, "no_trade_reasons": ["No candle data"],
                "factors": [], "evidence": [], "risks": [], "scenario": None, "levels": {}, "bars": 0, "method": STRATEGY_VERSION}

    row = frame.iloc[-1]
    close = float(df["close"].iloc[-1])
    label, total = row["label"], float(row["total"])
    bars = len(df)
    last_time = df.index[-1].to_pydatetime()

    data_issues = []
    if bars < MIN_BARS:
        data_issues.append(f"Only {bars} completed candles (need {MIN_BARS})")
    if now - last_time > MAX_HISTORY_AGE[timeframe]:
        data_issues.append(f"Latest completed candle is from {last_time:%d %b %Y %H:%M}; data looks stale")
    if quote_freshness in ("stale", "unavailable"):
        data_issues.append(f"Current quote is {quote_freshness}")

    directional = label in BUY_LABELS or label in SELL_LABELS
    gates = gate_reasons(row, cfg) if directional else []
    reasons = data_issues + gates
    actionable = directional and not reasons

    details = _factor_details(df, ind, row, timeframe)
    factors = [
        {"key": k, "name": FACTOR_NAMES[k], "points": float(row[f"{k}_pts"]), "max": m, "detail": details[k],
         "available": k != "news"}
        for k, m in MAX_POINTS.items()
    ]

    atr = clean(row["atr"])
    scenario = None
    long_side = label in BUY_LABELS
    if actionable and atr and (long_side or timeframe != "1d"):
        d = 1 if long_side else -1
        R = cfg.stop_atr * atr
        scenario = {
            "direction": "long" if long_side else "short",
            "entry_low": round(close - (0.1 if long_side else 0.2) * atr, 2),
            "entry_high": round(close + (0.2 if long_side else 0.1) * atr, 2),
            "stop_loss": round(close - d * R, 2),
            "target": round(close + d * cfg.target1_r * R, 2),
            "target2": round(close + d * cfg.target2_r * R, 2),
            "risk_reward": round(float(row["rr_long"] if long_side else row["rr_short"]), 2),
            "target_capped_by": None,
            "basis": f"Stop {cfg.stop_atr:g}×ATR; target 1 = {cfg.target1_r:g}R, target 2 = {cfg.target2_r:g}R. "
                     "Reward/risk measured to the nearest validated swing level. A scenario, not a forecast.",
        }

    risks = []
    rsi = clean(ind["rsi14"].iloc[-1])
    if rsi is not None and (rsi > 70 or rsi < 30):
        risks.append(f"RSI {rsi:.1f} is stretched — mean-reversion risk")
    if row["high_vix"]:
        risks.append(f"India VIX {row['vix']:.1f} is elevated — wider market swings")
    if atr and atr / close * 100 > (3 if timeframe == "1d" else 1.2):
        risks.append(f"High volatility: ATR is {atr / close * 100:.2f}% of price")
    rv = clean(row["rvol"])
    if rv is not None and rv < 0.6:
        risks.append(f"Thin participation: volume {rv:.2f}× average")
    if label in SELL_LABELS and timeframe == "1d":
        risks.append("Daily SELL means avoid/exit longs — short positions cannot be carried overnight in the cash market")

    return {
        "status": "no_trade" if reasons else "ok",
        "signal": label,
        "score": total,
        # Trend + momentum + volume + breakout only (% of 70 pts): the stock without the market.
        "stock_strength": clean(row.get("stock_strength")),
        "actionable": actionable,
        "no_trade_reasons": reasons,
        "factors": factors,
        # Kept for components that list generic evidence rows.
        "evidence": [{"factor": f["name"], "weight": f["max"], "score": round(2 * f["points"] / f["max"] - 1, 3), "detail": f["detail"]}
                     for f in factors],
        "regime": {"label": row["regime"], "vix": clean(row["vix"]), "high_vix": bool(row["high_vix"])},
        "risks": risks,
        "scenario": scenario,
        "levels": {"support": clean(row["support"]), "resistance": clean(row["resistance"]), "atr": atr},
        "model_probability": None,
        "bars": bars,
        "last_candle_time": last_time.isoformat(),
        "method": STRATEGY_VERSION,
    }
