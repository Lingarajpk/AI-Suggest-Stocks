"""Multi-Factor Confirmation Engine (strategy "confluence_v1").

A 100-point score built from independent factors, each scored on a bullish scale where
the factor's midpoint is neutral (so an all-neutral stock scores 50):

    Market regime   20  NIFTY 50 trend (EMA 20/50/200) damped by high India VIX
    Stock trend     20  price vs EMA 20/50/200 + higher-highs/higher-lows structure
    Momentum        20  RSI, MACD vs signal, +DI/-DI; halved when ADX is weak
    Volume          15  relative volume confirming the bar's direction
    Breakout / S&R  15  close beyond the prior N-bar high/low (stronger with volume), VWAP
    News sentiment  10  no licensed news feed configured -> neutral 5, never fabricated

Labels (signal strength, not accuracy):  85+ STRONG BUY, 70+ BUY, 55+ WATCH, 45+ HOLD,
30+ SELL, below 30 STRONG SELL. A BUY/SELL label becomes actionable only when every
NO TRADE gate passes. Everything is vectorised so the identical rules drive live
signals and the backtest.
"""

from dataclasses import asdict, dataclass, field, replace

import numpy as np
import pandas as pd

from app.market_session import IST

STRATEGY_VERSION = "confluence_v1"
MAX_POINTS = {"regime": 20, "trend": 20, "momentum": 20, "volume": 15, "breakout": 15, "news": 10}
BUY_LABELS = ("STRONG BUY", "BUY")
SELL_LABELS = ("STRONG SELL", "SELL")


@dataclass(frozen=True)
class StrategyConfig:
    strong_buy: float = 85
    buy: float = 70
    watch: float = 55
    hold: float = 45
    sell: float = 30  # below this: STRONG SELL
    rsi_bull: float = 55
    rsi_bear: float = 45
    rsi_extreme_high: float = 75
    rsi_extreme_low: float = 25
    adx_min: float = 20
    rvol_strong: float = 1.5
    rvol_ok: float = 1.0
    breakout_lookback: int = 20
    structure_lookback: int = 10
    resistance_lookback: int = 60
    vix_high: float = 22
    stop_atr: float = 1.5
    target1_r: float = 2.0
    target2_r: float = 3.0
    min_rr: float = 2.0
    # Backtested exception to the regime gate: a stock whose own factors (trend, momentum, volume,
    # breakout = 70 pts) score at least this % AND that has just broken out may trade against the
    # market regime. None = strict spec behaviour (no exception).
    regime_exception_strength: float | None = None
    # Average traded value (close x volume) per bar, in Rs crore, below which a stock is illiquid.
    min_value_cr: dict = field(default_factory=lambda: {"1d": 5.0, "1h": 1.0, "15m": 0.25, "1m": 0.02})

    def label(self, score: float) -> str:
        if score >= self.strong_buy:
            return "STRONG BUY"
        if score >= self.buy:
            return "BUY"
        if score >= self.watch:
            return "WATCH"
        if score >= self.hold:
            return "HOLD"
        if score >= self.sell:
            return "SELL"
        return "STRONG SELL"

    def as_dict(self) -> dict:
        return asdict(self)

    def with_params(self, **kw) -> "StrategyConfig":
        return replace(self, **kw)


DEFAULT_CONFIG = StrategyConfig()


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def regime_frame(index_daily: pd.DataFrame, vix_daily: pd.DataFrame | None, cfg: StrategyConfig = DEFAULT_CONFIG) -> pd.DataFrame:
    """Daily market regime from NIFTY 50 (and India VIX when available).

    Returns a frame indexed by the time each day's regime becomes *known* (15:30 IST of that
    day), so it can be as-of joined to stock bars without look-ahead.
    """
    if index_daily is None or index_daily.empty:
        return pd.DataFrame()
    c = index_daily["close"]
    e20, e50, e200 = _ema(c, 20), _ema(c, 50), _ema(c, 200)
    votes = pd.concat(
        [np.sign(c - e200), np.sign(e50 - e200), np.sign(c - e50), np.sign(e20 - e20.shift(5))], axis=1
    )
    b = votes.mean(axis=1, skipna=True)
    out = pd.DataFrame({"regime_b": b, "nifty_close": c, "nifty_ema50": e50, "nifty_ema200": e200})
    out["vix"] = np.nan
    if vix_daily is not None and not vix_daily.empty:
        out["vix"] = vix_daily["close"].reindex(out.index, method="ffill")
    high_vix = out["vix"] > cfg.vix_high
    # Risk-off: a bullish reading under high volatility counts for half.
    out.loc[high_vix & (out["regime_b"] > 0), "regime_b"] *= 0.5
    out["regime"] = np.select([out["regime_b"] >= 0.5, out["regime_b"] <= -0.5], ["BULLISH", "BEARISH"], "NEUTRAL")
    out["high_vix"] = high_vix
    known_at = [pd.Timestamp(t.date()).tz_localize(IST) + pd.Timedelta(hours=15, minutes=30) for t in out.index]
    out.index = pd.DatetimeIndex(known_at)
    return out.dropna(subset=["regime_b"])


def align_regime(bars_index: pd.DatetimeIndex, regime: pd.DataFrame) -> pd.DataFrame:
    """Regime known at each bar's start time (the previous session's close for intraday and daily bars)."""
    cols = ["regime_b", "regime", "vix", "high_vix", "nifty_close"]
    if regime is None or regime.empty:
        return pd.DataFrame({"regime_b": np.nan, "regime": "UNKNOWN", "vix": np.nan, "high_vix": False, "nifty_close": np.nan}, index=bars_index)
    left = pd.DataFrame({"t": bars_index}).sort_values("t")
    right = regime[cols].reset_index(names="t").sort_values("t")
    merged = pd.merge_asof(left, right, on="t", direction="backward").set_index("t")
    merged["regime"] = merged["regime"].fillna("UNKNOWN")
    merged["high_vix"] = merged["high_vix"].fillna(False).astype(bool)
    return merged.reindex(bars_index)


def swing_levels(high: pd.Series, low: pd.Series, close: pd.Series, lookback: int, k: int = 3) -> tuple[pd.Series, pd.Series]:
    """Nearest validated swing high above / swing low below each bar's close.

    A swing high at bar t is a high not exceeded by the k bars on either side; it is only
    known k bars later, so bar i considers pivots in [i - lookback, i - k]. NaN = none found.
    """
    h, lo, c = high.to_numpy(), low.to_numpy(), close.to_numpy()
    n = len(h)
    piv_hi = np.full(n, np.nan)
    piv_lo = np.full(n, np.nan)
    for t in range(k, n - k):
        if h[t] == h[t - k:t + k + 1].max():
            piv_hi[t] = h[t]
        if lo[t] == lo[t - k:t + k + 1].min():
            piv_lo[t] = lo[t]
    res = np.full(n, np.nan)
    sup = np.full(n, np.nan)
    for i in range(n):
        a, b = max(0, i - lookback), i - k + 1
        if b <= a:
            continue
        hi_w, lo_w = piv_hi[a:b], piv_lo[a:b]
        above = hi_w[hi_w > c[i]]
        below = lo_w[lo_w < c[i]]
        if above.size:
            res[i] = above.min()
        if below.size:
            sup[i] = below.max()
    return pd.Series(res, index=high.index), pd.Series(sup, index=high.index)


def _pts(b: pd.Series, max_pts: float) -> pd.Series:
    return (max_pts * (1 + b.clip(-1, 1)) / 2).round(1)


def confluence_frame(
    df: pd.DataFrame, ind: pd.DataFrame, regime: pd.DataFrame, timeframe: str, cfg: StrategyConfig = DEFAULT_CONFIG,
    levels: tuple[pd.Series, pd.Series] | None = None,
) -> pd.DataFrame:
    """Factor points, total score, label and NO TRADE gates for every bar."""
    close, high, low, vol = df["close"], df["high"], df["low"], df["volume"]
    intraday = timeframe != "1d"
    f = pd.DataFrame(index=df.index)

    # --- Market regime ---------------------------------------------------------------
    f["regime"] = regime["regime"].values
    f["regime_b"] = regime["regime_b"].values
    f["vix"] = regime["vix"].values
    f["high_vix"] = regime["high_vix"].values
    f["regime_pts"] = _pts(f["regime_b"].fillna(0), MAX_POINTS["regime"])

    # --- Stock trend -----------------------------------------------------------------
    n = cfg.structure_lookback
    hh = high.rolling(n).max() > high.shift(n).rolling(n).max()
    hl = low.rolling(n).min() > low.shift(n).rolling(n).min()
    lh = high.rolling(n).max() < high.shift(n).rolling(n).max()
    ll = low.rolling(n).min() < low.shift(n).rolling(n).min()
    structure = pd.Series(np.select([hh & hl, lh & ll], [1.0, -1.0], 0.0), index=df.index)
    structure = structure.where(high.shift(2 * n - 1).notna())
    trend_votes = pd.concat(
        [np.sign(close - ind["ema20"]), np.sign(ind["ema20"] - ind["ema50"]), np.sign(ind["ema50"] - ind["ema200"]), structure],
        axis=1,
    )
    f["trend_b"] = trend_votes.mean(axis=1, skipna=True)
    f["structure"] = structure
    f["trend_pts"] = _pts(f["trend_b"].fillna(0), MAX_POINTS["trend"])

    # --- Momentum --------------------------------------------------------------------
    rsi = ind["rsi14"]
    rsi_c = pd.Series(np.select([rsi > cfg.rsi_bull, rsi < cfg.rsi_bear], [1.0, -1.0], 0.0), index=df.index)
    rsi_c = rsi_c.where(~((rsi > cfg.rsi_extreme_high) | (rsi < cfg.rsi_extreme_low)), rsi_c * 0.5)  # stretched: half credit
    macd_c = np.sign(ind["macd"] - ind["macd_signal"])
    di_c = np.sign(ind["plus_di"] - ind["minus_di"])
    mom = pd.concat([rsi_c.where(rsi.notna()), macd_c, di_c], axis=1).mean(axis=1, skipna=True)
    adx = ind["adx14"]
    f["adx_weak"] = adx < cfg.adx_min
    f["momentum_b"] = mom.where(~f["adx_weak"], mom * 0.5)
    f["momentum_pts"] = _pts(f["momentum_b"].fillna(0), MAX_POINTS["momentum"])

    # --- Volume ----------------------------------------------------------------------
    rvol = ind["rel_volume"].replace([np.inf, -np.inf], np.nan)
    direction = np.sign(close - close.shift())
    vol_b = pd.Series(np.select([rvol >= cfg.rvol_strong, rvol >= cfg.rvol_ok], [1.0, 0.5], 0.0), index=df.index) * direction
    f["rvol"] = rvol
    f["volume_b"] = vol_b.fillna(0)
    f["volume_pts"] = _pts(f["volume_b"], MAX_POINTS["volume"])

    # --- Breakout / support-resistance -----------------------------------------------
    N = cfg.breakout_lookback
    prior_high = high.shift().rolling(N).max()
    prior_low = low.shift().rolling(N).min()
    strong = rvol >= cfg.rvol_strong
    bo = pd.Series(
        np.select(
            [(close > prior_high) & strong, close > prior_high, (close < prior_low) & strong, close < prior_low],
            [1.0, 0.5, -1.0, -0.5],
            0.0,
        ),
        index=df.index,
    )
    # Inside the range: mild tilt toward whichever edge price sits nearer.
    mid, half = (prior_high + prior_low) / 2, (prior_high - prior_low) / 2
    inside = (close <= prior_high) & (close >= prior_low)
    bo = bo.where(~inside, (((close - mid) / half.replace(0, np.nan)) * 0.3).fillna(0))
    if intraday:
        bo = bo + np.where(close > ind["vwap"], 0.2, np.where(close < ind["vwap"], -0.2, 0.0))
    f["breakout"] = np.select([close > prior_high, close < prior_low], ["UP", "DOWN"], "NONE")
    f["breakout_b"] = bo.clip(-1, 1).where(prior_high.notna())
    f["breakout_pts"] = _pts(f["breakout_b"].fillna(0), MAX_POINTS["breakout"])
    f["prior_high"], f["prior_low"] = prior_high, prior_low

    # --- News (not available: neutral, flagged) ---------------------------------------
    f["news_pts"] = MAX_POINTS["news"] / 2

    f["total"] = (f[["regime_pts", "trend_pts", "momentum_pts", "volume_pts", "breakout_pts", "news_pts"]].sum(axis=1)).round(1)
    f["label"] = [cfg.label(s) for s in f["total"]]

    # --- Risk / reward vs nearest overhead resistance (or support for shorts) ---------
    atr = ind["atr14"]
    R = cfg.stop_atr * atr
    # Swing levels don't depend on the tunable thresholds, so backtests pass them in precomputed.
    res, sup = levels if levels is not None else swing_levels(high, low, close, cfg.resistance_lookback)
    long_reward = np.where(res.notna(), np.minimum(res - close, cfg.target1_r * R), cfg.target1_r * R)
    short_reward = np.where(sup.notna(), np.minimum(close - sup, cfg.target1_r * R), cfg.target1_r * R)
    f["rr_long"] = pd.Series(long_reward, index=df.index) / R
    f["rr_short"] = pd.Series(short_reward, index=df.index) / R
    f["atr"] = atr
    f["resistance"], f["support"] = res, sup

    # --- Liquidity -------------------------------------------------------------------
    value_cr = (close * vol / 1e7).rolling(20).mean()
    f["avg_value_cr"] = value_cr
    f["illiquid"] = value_cr < cfg.min_value_cr.get(timeframe, 1.0)

    # --- Regime exception: very strong stock breaking out against the market -----------
    stock_pts = f[["trend_pts", "momentum_pts", "volume_pts", "breakout_pts"]].sum(axis=1)
    f["stock_strength"] = (100 * stock_pts / 70).round(1)
    if cfg.regime_exception_strength is not None:
        x = cfg.regime_exception_strength
        exc_buy = (f["regime"] != "BULLISH") & (f["stock_strength"] >= x) & (f["breakout"] == "UP")
        exc_sell = (f["regime"] != "BEARISH") & (f["stock_strength"] <= 100 - x) & (f["breakout"] == "DOWN")
        f.loc[exc_buy & ~f["label"].isin(BUY_LABELS), "label"] = "BUY"
        f.loc[exc_sell & ~f["label"].isin(SELL_LABELS), "label"] = "SELL"
        f["regime_exception"] = exc_buy | exc_sell
    else:
        f["regime_exception"] = False

    # --- NO TRADE gates (evaluated for BUY/SELL labels) -------------------------------
    conflict = (np.sign(f["trend_b"]) * np.sign(f["momentum_b"])) < 0
    is_buy = f["label"].isin(BUY_LABELS)
    is_sell = f["label"].isin(SELL_LABELS)
    f["gate_regime"] = (f["regime"] == "NEUTRAL") | (f["regime"] == "UNKNOWN") | (is_buy & (f["regime"] == "BEARISH")) | (
        is_sell & (f["regime"] == "BULLISH")
    )
    f["gate_regime"] = f["gate_regime"] & ~f["regime_exception"]
    f["gate_adx"] = f["adx_weak"].fillna(True)
    f["gate_conflict"] = conflict
    f["gate_liquidity"] = f["illiquid"].fillna(False) & (vol.rolling(20).sum() > 0)  # indices have no volume
    f["gate_rr"] = (is_buy & (f["rr_long"] < cfg.min_rr)) | (is_sell & (f["rr_short"] < cfg.min_rr))
    f["gate_data"] = f[["trend_b", "momentum_b", "breakout_b"]].isna().any(axis=1) | atr.isna()
    gates = ["gate_regime", "gate_adx", "gate_conflict", "gate_liquidity", "gate_rr", "gate_data"]
    f["blocked"] = f[gates].any(axis=1)
    f["actionable_buy"] = is_buy & ~f["blocked"]
    f["actionable_sell"] = is_sell & ~f["blocked"]
    return f


def gate_reasons(row: pd.Series, cfg: StrategyConfig = DEFAULT_CONFIG) -> list[str]:
    """Human-readable NO TRADE reasons for one bar of confluence_frame."""
    reasons = []
    if row["gate_data"]:
        reasons.append("Not enough history to compute every factor")
    if row["gate_regime"]:
        if row["regime"] in ("NEUTRAL", "UNKNOWN"):
            reasons.append(f"Market regime is {row['regime'].lower()} (NIFTY 50 trend unclear)")
        elif row["label"] in BUY_LABELS:
            reasons.append("BUY against a BEARISH market regime")
        else:
            reasons.append("SELL against a BULLISH market regime")
    if row["gate_adx"]:
        reasons.append(f"Weak trend: ADX below {cfg.adx_min:g}")
    if row["gate_conflict"]:
        reasons.append("Trend and momentum point in opposite directions")
    if row["gate_liquidity"]:
        reasons.append(f"Low liquidity: average traded value ₹{row['avg_value_cr']:.2f} Cr per bar")
    if row["gate_rr"]:
        rr = row["rr_long"] if row["label"] in BUY_LABELS else row["rr_short"]
        reasons.append(f"Reward/risk 1:{rr:.2f} below 1:{cfg.min_rr:g} (nearby {'resistance' if row['label'] in BUY_LABELS else 'support'})")
    return reasons
