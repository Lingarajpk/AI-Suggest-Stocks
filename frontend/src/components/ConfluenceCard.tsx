"use client";

import { Layers, ShieldAlert } from "lucide-react";
import { fmtPrice, fmtTime } from "@/lib/format";
import type { Signal, Timeframe } from "@/lib/types";
import { BUY_LABELS, SELL_LABELS } from "@/lib/types";
import { Panel, SignalBadge } from "./ui";

function FactorBar({ points, max, available }: { points: number; max: number; available: boolean }) {
  const pct = (100 * points) / max;
  const tone = !available ? "bg-faint" : pct >= 60 ? "bg-bull" : pct <= 40 ? "bg-bear" : "bg-muted";
  return (
    <div className="relative h-1.5 w-full rounded-full bg-line">
      <div className="absolute top-0 left-1/2 h-full w-px bg-faint" />
      <div className={`h-full rounded-full ${tone}`} style={{ width: `${pct}%` }} />
    </div>
  );
}

/** Spec card: signal strength, factor points, gates, scenario. Values come straight from the backend. */
export function ConfluenceCard({ sig, timeframe }: { sig: Signal; timeframe: Timeframe }) {
  const factors = sig.factors ?? [];
  const sc = sig.scenario;
  const directional = sig.signal != null && (BUY_LABELS.includes(sig.signal) || SELL_LABELS.includes(sig.signal));
  const direction = sig.signal && BUY_LABELS.includes(sig.signal) ? "Positive" : sig.signal && SELL_LABELS.includes(sig.signal) ? "Negative" : "None";

  return (
    <Panel
      title={
        <span className="inline-flex items-center gap-2">
          <Layers className="size-4 text-accent" /> Multi-factor confirmation
        </span>
      }
      action={<SignalBadge signal={sig} />}
    >
      <div className="flex items-end justify-between gap-3">
        <div>
          <p className="text-xs text-muted">Signal strength</p>
          <p className="tabular text-3xl font-semibold">
            {sig.score?.toFixed(0) ?? "—"}
            <span className="text-base text-faint">/100</span>
          </p>
          {sig.stock_strength != null && (
            <p className="text-[11px] text-muted" title="Trend + momentum + volume + breakout only — excludes market regime and news">
              Stock on its own: <span className="tabular font-semibold text-ink">{sig.stock_strength.toFixed(0)}/100</span>
            </p>
          )}
        </div>
        <dl className="grid grid-cols-[auto_auto] gap-x-3 gap-y-0.5 text-right text-xs">
          <dt className="text-muted">Expected direction</dt>
          <dd className={direction === "Positive" ? "text-bull" : direction === "Negative" ? "text-bear" : "text-faint"}>{direction}</dd>
          <dt className="text-muted">Model probability</dt>
          <dd className="text-faint" title="ML probability models are not built yet; never shown until validated out-of-sample">
            {sig.model_probability == null ? "Not available" : `${(sig.model_probability * 100).toFixed(0)}%`}
          </dd>
          <dt className="text-muted">Market regime</dt>
          <dd className={sig.regime?.label === "BULLISH" ? "text-bull" : sig.regime?.label === "BEARISH" ? "text-bear" : "text-warn"}>
            {sig.regime?.label ?? "—"}
            {sig.regime?.vix != null && <span className="text-faint"> · VIX {sig.regime.vix.toFixed(1)}</span>}
          </dd>
        </dl>
      </div>

      <ul className="mt-4 space-y-2.5">
        {factors.map((f) => (
          <li key={f.key}>
            <div className="flex items-baseline justify-between gap-2 text-xs">
              <span className="font-medium">{f.name}</span>
              <span className={`tabular ${f.available ? "" : "text-faint"}`}>
                {f.points.toFixed(f.points % 1 ? 1 : 0)}/{f.max}
                {!f.available && " (N/A)"}
              </span>
            </div>
            <FactorBar points={f.points} max={f.max} available={f.available} />
            <p className="mt-0.5 text-[11px] text-muted">{f.detail}</p>
          </li>
        ))}
      </ul>

      {sig.no_trade_reasons.length > 0 && (
        <div className="mt-4 rounded-lg border border-warn/30 bg-warn/5 p-3 text-xs text-warn">
          <p className="mb-1 font-semibold">
            NO TRADE{directional ? ` — ${sig.signal} blocked` : ""}
          </p>
          <ul className="space-y-0.5">
            {sig.no_trade_reasons.map((r) => (
              <li key={r}>• {r}</li>
            ))}
          </ul>
        </div>
      )}
      {!directional && sig.no_trade_reasons.length === 0 && (
        <p className="mt-4 rounded-lg border border-line p-3 text-xs text-muted">
          {sig.signal} — not enough confirmation for a BUY (70+) or SELL (below 45). No trade is suggested.
        </p>
      )}

      {sc ? (
        <dl className="mt-4 grid grid-cols-2 gap-y-1 border-t border-line pt-3 text-sm">
          <dt className="text-muted">Entry zone</dt>
          <dd className="tabular text-right">
            {fmtPrice(sc.entry_low)}–{fmtPrice(sc.entry_high)}
          </dd>
          <dt className="text-muted">Stop-loss</dt>
          <dd className="tabular text-right text-bear">{fmtPrice(sc.stop_loss)}</dd>
          <dt className="text-muted">Target 1 (2R)</dt>
          <dd className="tabular text-right text-bull">{fmtPrice(sc.target)}</dd>
          <dt className="text-muted">Target 2 (3R)</dt>
          <dd className="tabular text-right text-bull">{sc.target2 != null ? fmtPrice(sc.target2) : "—"}</dd>
          <dt className="text-muted">Reward / risk</dt>
          <dd className="tabular text-right">1 : {sc.risk_reward.toFixed(2)}</dd>
          <dd className="col-span-2 mt-1 text-[11px] text-faint">{sc.basis}</dd>
        </dl>
      ) : (
        directional &&
        timeframe === "1d" &&
        sig.signal &&
        SELL_LABELS.includes(sig.signal) && (
          <p className="mt-4 text-xs text-muted">Daily SELL = avoid new buys / consider exiting existing longs. Overnight short selling isn&apos;t possible in the cash market.</p>
        )
      )}

      {sig.risks.length > 0 && (
        <div className="mt-4 border-t border-line pt-3">
          <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-warn">
            <ShieldAlert className="size-3.5" /> Risks
          </p>
          <ul className="space-y-0.5 text-xs text-muted">
            {sig.risks.map((r) => (
              <li key={r}>• {r}</li>
            ))}
          </ul>
        </div>
      )}

      <p className="mt-4 text-[11px] leading-relaxed text-faint">
        ⚠ Model-based scenario, not a guaranteed result. The score is signal strength, not accuracy. {sig.method} · candle {fmtTime(sig.last_candle_time, true)} IST.
        See the Backtest page for measured out-of-sample performance.
      </p>
    </Panel>
  );
}
