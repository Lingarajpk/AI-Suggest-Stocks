"use client";

import { useMemo, useRef, useState } from "react";
import { FlaskConical, Play } from "lucide-react";
import { TIMEFRAME_LABEL, useBacktest, useHealth } from "@/lib/api";
import { fmtDate, fmtTime } from "@/lib/format";
import type { BacktestMetrics, Timeframe } from "@/lib/types";
import { useQuoteStream } from "@/lib/useQuoteStream";
import { AppHeader } from "./AppHeader";
import { Disclaimer } from "./Disclaimer";
import { StatusNotices } from "./StatusNotices";
import { Panel, SkeletonRows } from "./ui";

const TFS: Timeframe[] = ["1d", "15m"];
const pct = (v: number | null | undefined, d = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%`);
const num = (v: number | null | undefined, d = 2) => (v == null ? "—" : v.toFixed(d));
const tone = (v: number | null | undefined) => (v == null ? "" : v > 0 ? "text-bull" : v < 0 ? "text-bear" : "");

function Verdict({ m }: { m: BacktestMetrics }) {
  if (!m.count) return <p className="text-sm text-muted">No out-of-sample trades.</p>;
  const edge = (m.expectancy_pct ?? 0) > 0 && (m.profit_factor ?? 0) > 1;
  return (
    <p className={`rounded-lg border p-3 text-sm ${edge ? "border-bull/30 bg-bull/5 text-bull" : "border-bear/30 bg-bear/5 text-bear"}`}>
      {edge
        ? `Out of sample, the strategy made ${pct(m.expectancy_pct, 3)} per trade after costs (profit factor ${num(m.profit_factor)}). This is a historical result, not a promise.`
        : `Out of sample, the strategy LOST ${pct(m.expectancy_pct, 3)} per trade after costs (profit factor ${num(m.profit_factor)} — below 1 means losses outweighed gains). It has not shown an edge; treat its signals with caution.`}
    </p>
  );
}

function MetricRow({ name, m }: { name: string; m: BacktestMetrics }) {
  return (
    <tr className="border-b border-line/60">
      <td className="py-2 pr-3 text-xs">{name}</td>
      <td className="tabular py-2 text-right">{m.count}</td>
      <td className="tabular py-2 text-right">{m.win_rate == null ? "—" : `${m.win_rate}%`}</td>
      <td className={`tabular py-2 text-right ${tone(m.avg_win_pct)}`}>{pct(m.avg_win_pct)}</td>
      <td className={`tabular py-2 text-right ${tone(m.avg_loss_pct)}`}>{pct(m.avg_loss_pct)}</td>
      <td className={`tabular py-2 text-right font-semibold ${tone(m.expectancy_pct)}`}>{pct(m.expectancy_pct, 3)}</td>
      <td className="tabular py-2 text-right">{num(m.profit_factor)}</td>
      <td className={`tabular py-2 text-right ${tone(m.max_drawdown_pct)}`}>{pct(m.max_drawdown_pct)}</td>
    </tr>
  );
}

const HEAD = ["Trades", "Win rate", "Avg win", "Avg loss", "Expectancy", "Profit factor", "Max drawdown"];

const W = 800;
const H = 220;
const P = { l: 48, r: 12, t: 12, b: 24 };

/** Single-series cumulative net return; hover shows the trade-by-trade value. */
function EquityCurve({ points }: { points: { time: string; equity_pct: number }[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const ref = useRef<SVGSVGElement>(null);
  const { xs, ys, y0, ticks } = useMemo(() => {
    const vals = points.map((p) => p.equity_pct);
    const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
    const span = hi - lo || 1;
    const y = (v: number) => P.t + (H - P.t - P.b) * (1 - (v - lo) / span);
    const x = (i: number) => P.l + ((W - P.l - P.r) * i) / Math.max(1, points.length - 1);
    const step = Math.pow(10, Math.floor(Math.log10(span))) * (span / Math.pow(10, Math.floor(Math.log10(span))) > 5 ? 2 : 1);
    const t: number[] = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) t.push(v);
    return { xs: points.map((_, i) => x(i)), ys: vals.map(y), y0: y(0), ticks: t.map((v) => ({ v, y: y(v) })) };
  }, [points]);
  if (points.length < 2) return <p className="text-sm text-faint">Not enough trades to draw a curve.</p>;
  const d = xs.map((x, i) => `${i ? "L" : "M"}${x.toFixed(1)},${ys[i].toFixed(1)}`).join("");
  const last = points[points.length - 1].equity_pct;

  const onMove = (e: React.PointerEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const xPos = ((e.clientX - r.left) / r.width) * W;
    let best = 0;
    xs.forEach((x, i) => {
      if (Math.abs(x - xPos) < Math.abs(xs[best] - xPos)) best = i;
    });
    setHover(best);
  };

  return (
    <div className="relative overflow-x-auto">
      <svg
        ref={ref}
        viewBox={`0 0 ${W} ${H}`}
        className="h-[220px] w-full min-w-[480px]"
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
        role="img"
        aria-label={`Cumulative out-of-sample net return across ${points.length} trades, ending at ${pct(last)}`}
      >
        {ticks.map((t) => (
          <g key={t.v}>
            <line x1={P.l} x2={W - P.r} y1={t.y} y2={t.y} stroke="var(--color-line)" strokeWidth={1} />
            <text x={P.l - 6} y={t.y + 3} textAnchor="end" fontSize={10} fill="var(--color-muted)">
              {t.v.toFixed(0)}%
            </text>
          </g>
        ))}
        <line x1={P.l} x2={W - P.r} y1={y0} y2={y0} stroke="var(--color-faint)" strokeWidth={1} />
        <path d={d} fill="none" stroke="var(--color-accent)" strokeWidth={2} strokeLinejoin="round" />
        {hover != null && (
          <>
            <line x1={xs[hover]} x2={xs[hover]} y1={P.t} y2={H - P.b} stroke="var(--color-muted)" strokeWidth={1} strokeDasharray="3 3" />
            <circle cx={xs[hover]} cy={ys[hover]} r={4} fill="var(--color-accent)" stroke="var(--color-panel)" strokeWidth={2} />
          </>
        )}
        <text x={P.l} y={H - 6} fontSize={10} fill="var(--color-muted)">
          {fmtDate(points[0].time)}
        </text>
        <text x={W - P.r} y={H - 6} fontSize={10} fill="var(--color-muted)" textAnchor="end">
          {fmtDate(points[points.length - 1].time)}
        </text>
      </svg>
      {hover != null && (
        <div className="pointer-events-none absolute top-2 right-2 rounded-md border border-line bg-panel px-2 py-1 text-xs shadow">
          <p className="text-muted">
            Trade {hover + 1} · {fmtDate(points[hover].time)}
          </p>
          <p className={`tabular font-semibold ${tone(points[hover].equity_pct)}`}>{pct(points[hover].equity_pct)}</p>
        </div>
      )}
    </div>
  );
}

export function BacktestView() {
  const health = useHealth();
  const stream = useQuoteStream();
  const [tf, setTf] = useState<Timeframe>("1d");
  const { data, isLoading, mutate } = useBacktest(tf);
  const res = data?.result;
  const job = data?.job;
  const running = job?.status === "running";

  const run = async () => {
    await fetch(`/api/backtest/run?timeframe=${tf}`, { method: "POST" });
    mutate();
  };

  return (
    <>
      <AppHeader health={health.data} healthError={health.error} stream={stream.status} lastUpdate={stream.lastUpdate} alerts={stream.alerts} latestAlert={stream.latestAlert} />
      <main className="mx-auto w-full min-w-0 max-w-[1400px] space-y-5 px-4 py-5 sm:px-6">
        <StatusNotices health={health.data} healthError={health.error} streamError={stream.error} />
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
              <FlaskConical className="size-6 text-accent" /> Strategy backtest
            </h1>
            <p className="text-sm text-muted">Multi-Factor Confirmation Engine · walk-forward, out-of-sample, after costs</p>
          </div>
          <div className="flex items-center gap-2">
            <div className="flex rounded-lg border border-line bg-panel p-1">
              {TFS.map((t) => (
                <button
                  key={t}
                  onClick={() => setTf(t)}
                  className={`rounded-md px-3 py-1.5 text-xs font-medium ${t === tf ? "bg-accent/15 text-accent" : "text-muted hover:text-ink"}`}
                >
                  {TIMEFRAME_LABEL[t]}
                </button>
              ))}
            </div>
            <button
              onClick={run}
              disabled={running}
              className="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-bg hover:bg-accent/90 disabled:opacity-50"
            >
              <Play className="size-3.5" /> {running ? "Running…" : "Re-run backtest"}
            </button>
          </div>
        </div>
        {running && <p className="text-xs text-muted">{job?.message}</p>}
        {job?.status === "error" && <p className="text-xs text-bear">Backtest failed: {job.message}</p>}

        {isLoading ? (
          <SkeletonRows rows={6} />
        ) : !res ? (
          <Panel>
            <p className="text-sm text-muted">No backtest has been run for {TIMEFRAME_LABEL[tf]} candles yet. Click &ldquo;Re-run backtest&rdquo;.</p>
          </Panel>
        ) : (
          <>
            <Panel title="Out-of-sample verdict" action={<span className="text-xs text-muted">generated {fmtTime(res.generated_at, true)} IST</span>}>
              <Verdict m={res.walk_forward.out_of_sample} />
              <p className="mt-3 text-xs text-muted">
                {res.universe.length} stocks · {res.period ? `${fmtDate(res.period[0])} → ${fmtDate(res.period[1])}` : ""} · costs {res.cost_round_trip_pct}% per round
                trip incl. slippage · {res.strategy}
              </p>
            </Panel>

            <Panel title="Results">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs text-muted">
                      <th className="py-2 text-left font-medium">Evaluation</th>
                      {HEAD.map((h) => (
                        <th key={h} className="py-2 text-right font-medium">
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    <MetricRow name="Walk-forward out-of-sample (headline)" m={res.walk_forward.out_of_sample} />
                    <MetricRow name="  · BUY trades" m={res.walk_forward.out_of_sample_by_side.buy} />
                    {res.walk_forward.out_of_sample_by_side.sell.count > 0 && <MetricRow name="  · SELL (short) trades" m={res.walk_forward.out_of_sample_by_side.sell} />}
                    <MetricRow name="Default thresholds, same test period" m={res.walk_forward.default_params_same_period} />
                    <MetricRow name="In-sample, default thresholds, full period (optimistic)" m={res.walk_forward.in_sample_default_full_period} />
                  </tbody>
                </table>
              </div>
              <p className="mt-2 text-[11px] text-faint">
                Expectancy = average net return per trade. Profit factor = gross profits ÷ gross losses. Drawdown is on the cumulative per-trade return with equal
                position sizes.
              </p>
            </Panel>

            <Panel title="Cumulative net return — out-of-sample trades">
              <EquityCurve points={res.equity_curve} />
            </Panel>

            <Panel title="Walk-forward folds">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs text-muted">
                      <th className="py-2 text-left font-medium">Fold</th>
                      <th className="py-2 text-left font-medium">Trained on data up to</th>
                      <th className="py-2 text-left font-medium">Tested on (unseen)</th>
                      <th className="py-2 text-left font-medium">Locked thresholds</th>
                      <th className="py-2 text-right font-medium">Trades</th>
                      <th className="py-2 text-right font-medium">Win rate</th>
                      <th className="py-2 text-right font-medium">Expectancy</th>
                    </tr>
                  </thead>
                  <tbody>
                    {res.walk_forward.folds.map((f) => (
                      <tr key={f.fold} className="border-b border-line/60">
                        <td className="py-2">{f.fold}</td>
                        <td className="py-2 text-xs">{fmtDate(f.train_window[1])}</td>
                        <td className="py-2 text-xs">
                          {fmtDate(f.test_window[0])} → {fmtDate(f.test_window[1])}
                        </td>
                        <td className="tabular py-2 text-xs text-muted">
                          BUY ≥ {f.chosen_params.buy} · RVOL ≥ {f.chosen_params.rvol_strong} · ADX ≥ {f.chosen_params.adx_min}
                        </td>
                        <td className="tabular py-2 text-right">{f.test.count}</td>
                        <td className="tabular py-2 text-right">{f.test.win_rate == null ? "—" : `${f.test.win_rate}%`}</td>
                        <td className={`tabular py-2 text-right ${tone(f.test.expectancy_pct)}`}>{pct(f.test.expectancy_pct, 3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-2 text-[11px] text-faint">
                For each fold, the thresholds with the best net expectancy on earlier data only were locked, then tested on the next unseen period (expanding window,
                27 combinations).
              </p>
            </Panel>

            <Panel title="Out-of-sample results by stock">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs text-muted">
                      <th className="py-2 text-left font-medium">Stock</th>
                      <th className="py-2 text-right font-medium">Trades</th>
                      <th className="py-2 text-right font-medium">Win rate</th>
                      <th className="py-2 text-right font-medium">Expectancy</th>
                      <th className="py-2 text-right font-medium">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(res.per_symbol)
                      .sort((a, b) => (b[1].expectancy_pct ?? -99) - (a[1].expectancy_pct ?? -99))
                      .map(([s, m]) => (
                        <tr key={s} className="border-b border-line/60">
                          <td className="py-2 font-medium">{s}</td>
                          <td className="tabular py-2 text-right">{m.count}</td>
                          <td className="tabular py-2 text-right">{m.win_rate == null ? "—" : `${m.win_rate}%`}</td>
                          <td className={`tabular py-2 text-right ${tone(m.expectancy_pct)}`}>{pct(m.expectancy_pct, 3)}</td>
                          <td className={`tabular py-2 text-right ${tone(m.total_pnl_pct)}`}>{pct(m.total_pnl_pct)}</td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-2 text-[11px] text-faint">Per-stock samples are small; individual numbers are noisy.</p>
            </Panel>

            <Panel title="Caveats">
              <ul className="space-y-1 text-xs text-muted">
                {res.caveats.map((c) => (
                  <li key={c}>• {c}</li>
                ))}
              </ul>
            </Panel>
          </>
        )}
      </main>
      <Disclaimer />
    </>
  );
}
