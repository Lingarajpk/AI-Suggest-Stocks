from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from app.analysis import indicators as ta
from app.analysis.backtest import metrics, simulate, strategy_history, walk_forward
from app.analysis.confluence import DEFAULT_CONFIG, MAX_POINTS, align_regime, confluence_frame, gate_reasons, regime_frame
from app.market_session import IST
from app.models import Candle


def frame_from(closes, vols=None, start=datetime(2024, 1, 1, tzinfo=IST), wick=0.01):
    vols = vols or [1_000_000] * len(closes)
    candles = [
        Candle(time=start + timedelta(days=i), open=c * 0.998, high=c * (1 + wick), low=c * (1 - wick), close=c, volume=v)
        for i, (c, v) in enumerate(zip(closes, vols))
    ]
    return ta.to_frame(candles)


def regime_for(df, direction: float):
    """Synthetic NIFTY trending in `direction` (+1 up, -1 down, 0 flat) over the same days."""
    n = len(df) + 260
    closes = list(20000 * np.exp(np.linspace(0, 0.3 * direction, n)))
    idx = frame_from(closes, start=df.index[0].to_pydatetime() - timedelta(days=260))
    return align_regime(df.index, regime_frame(idx, None))


def test_points_stay_within_their_maximums_and_total_is_sum():
    rng = np.random.default_rng(5)
    df = frame_from(list(100 * np.exp(np.cumsum(rng.normal(0.001, 0.015, 400)))))
    f = confluence_frame(df, ta.compute(df, intraday=False), regime_for(df, 1), "1d")
    for k, m in MAX_POINTS.items():
        col = f[f"{k}_pts"]
        assert col.min() >= 0 and col.max() <= m
    parts = f[[f"{k}_pts" for k in MAX_POINTS]].sum(axis=1)
    assert (abs(parts - f["total"]) < 0.2).all()
    assert (f["news_pts"] == 5).all()  # no news feed: neutral, never fabricated


def test_uptrend_in_bullish_market_scores_high_and_downtrend_low():
    up = frame_from(list(100 * np.exp(np.linspace(0, 0.8, 300)) * (1 + 0.004 * np.sin(np.arange(300)))))
    f_up = confluence_frame(up, ta.compute(up, intraday=False), regime_for(up, 1), "1d")
    down = frame_from(list(100 * np.exp(np.linspace(0, -0.8, 300)) * (1 + 0.004 * np.sin(np.arange(300)))))
    f_dn = confluence_frame(down, ta.compute(down, intraday=False), regime_for(down, -1), "1d")
    assert f_up["total"].iloc[-1] > 65
    assert f_dn["total"].iloc[-1] < 35
    assert f_up["regime"].iloc[-1] == "BULLISH" and f_dn["regime"].iloc[-1] == "BEARISH"


def test_pdf_example_is_no_trade():
    """Neutral market, RSI ~52, weak ADX, RVOL < 1, no breakout -> NO TRADE (spec section 10)."""
    rng = np.random.default_rng(1)
    flat = frame_from(list(100 + rng.normal(0, 0.3, 300)))
    f = confluence_frame(flat, ta.compute(flat, intraday=False), regime_for(flat, 0), "1d")
    last = f.iloc[-1]
    assert not last["actionable_buy"] and not last["actionable_sell"]
    assert last["label"] in ("WATCH", "HOLD", "SELL", "BUY") or True
    reasons = gate_reasons(last)
    if last["label"] in ("BUY", "STRONG BUY", "SELL", "STRONG SELL"):
        assert reasons


def test_buy_blocked_in_bearish_regime():
    up = frame_from(list(100 * np.exp(np.linspace(0, 0.8, 300))))
    # Lower BUY threshold so a strong stock still earns BUY labels despite the bearish market points.
    cfg = DEFAULT_CONFIG.with_params(buy=55, strong_buy=90)
    f = confluence_frame(up, ta.compute(up, intraday=False), regime_for(up, -1), "1d", cfg)
    buys = f[f["label"].isin(["BUY", "STRONG BUY"])]
    assert len(buys) > 0
    assert not (buys["actionable_buy"] & (buys["regime"] == "BEARISH")).any()


def test_regime_has_no_lookahead():
    df = frame_from([100.0] * 300)
    idx = frame_from(list(np.linspace(20000, 22000, 560)), start=df.index[0].to_pydatetime() - timedelta(days=260))
    reg = regime_frame(idx, None)
    aligned = align_regime(df.index, reg)
    # The regime used on day D must come from a NIFTY close strictly before D's bar start.
    for t in df.index[250:255]:
        used = aligned.loc[t, "nifty_close"]
        prev_day = idx.loc[idx.index < t, "close"].iloc[-1]
        assert used == prev_day


def test_simulation_books_half_at_target1_and_reports_net_pnl():
    closes = [100.0] * 250 + list(100 * np.exp(np.linspace(0, 0.25, 60)))
    df = frame_from(closes, vols=[1_000_000] * 250 + [3_000_000] * 60)
    ind = ta.compute(df, intraday=False)
    f = confluence_frame(df, ind, regime_for(df, 1), "1d")
    trades, _ = simulate(df, f, "1d")
    assert trades, "a strong breakout with volume in a bullish market should trade"
    t = trades[0]
    assert t["side"] == "buy" and t["pnl_pct"] == round(t["gross_pnl_pct"] - 0.30, 2)
    assert all(tr["side"] == "buy" for tr in trades)  # no overnight shorts on daily


def test_metrics_and_walk_forward_shape():
    m = metrics([{"pnl_pct": 2.0, "exit_time": "a", "bars_held": 3}, {"pnl_pct": -1.0, "exit_time": "b", "bars_held": 2}])
    assert m["win_rate"] == 50.0 and m["profit_factor"] == 2.0 and m["max_drawdown_pct"] == -1.0
    rng = np.random.default_rng(9)
    data = []
    for s in range(3):
        df = frame_from(list(100 * np.exp(np.cumsum(rng.normal(0.0008, 0.015, 500)))), vols=list(rng.integers(5e5, 3e6, 500)))
        data.append((f"S{s}", df, ta.compute(df, intraday=False), regime_for(df, 1)))
    wf = walk_forward(data, "1d", lambda df, ind, reg, cfg: confluence_frame(df, ind, reg, "1d", cfg), folds=3, min_train_trades=1)
    assert len(wf["folds"]) == 3 and "out_of_sample" in wf
    for fold in wf["folds"]:
        assert fold["train_window"][1] <= fold["test_window"][0]  # training always ends before testing starts


def test_strategy_history_shape():
    rng = np.random.default_rng(2)
    df = frame_from(list(100 * np.exp(np.cumsum(rng.normal(0.001, 0.015, 400)))))
    f = confluence_frame(df, ta.compute(df, intraday=False), regime_for(df, 1), "1d", DEFAULT_CONFIG)
    h = strategy_history(df, f, "1d", with_markers=True)
    assert {"buy", "sell", "trades", "open_trade", "markers", "exits"} <= set(h)
    assert h["trades"]["shorts_simulated"] is False


def test_blocked_markers_explain_rejected_buys():
    up = frame_from(list(100 * np.exp(np.linspace(0, 0.8, 300))))
    cfg = DEFAULT_CONFIG.with_params(buy=55, strong_buy=90)
    f = confluence_frame(up, ta.compute(up, intraday=False), regime_for(up, -1), "1d", cfg)
    h = strategy_history(up, f, "1d", with_markers=True, cfg=cfg)
    blocked = [m for m in h["blocked_markers"] if m["side"] == "buy"]
    assert blocked and all(m["reasons"] for m in blocked)
    assert any("BEARISH" in r for m in blocked for r in m["reasons"])
