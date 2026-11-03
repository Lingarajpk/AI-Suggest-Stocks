"use client";

import { Gauge } from "lucide-react";
import { useRegime } from "@/lib/api";
import { fmtDate, fmtPrice } from "@/lib/format";

const STYLE = {
  BULLISH: "border-bull/30 bg-bull/5 text-bull",
  BEARISH: "border-bear/30 bg-bear/5 text-bear",
  NEUTRAL: "border-warn/30 bg-warn/5 text-warn",
} as const;

const MEANING = {
  BULLISH: "BUY signals allowed; SELL signals against the market are blocked.",
  BEARISH: "BUY signals are blocked; only SELL / avoid signals can pass.",
  NEUTRAL: "Market direction unclear — every BUY/SELL is blocked (NO TRADE) until it clears.",
} as const;

/** Market regime gate of the confirmation engine (NIFTY 50 trend + India VIX). */
export function RegimeBanner() {
  const { data } = useRegime();
  if (!data || data.status !== "ok" || !data.regime) return null;
  const r = data.regime;
  return (
    <div className={`flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border px-4 py-3 text-sm ${STYLE[r]}`}>
      <span className="inline-flex items-center gap-2 font-semibold">
        <Gauge className="size-4" /> Market regime: {r}
      </span>
      <span className="tabular text-xs text-muted">
        NIFTY 50 {fmtPrice(data.nifty_close)} · EMA50 {fmtPrice(data.nifty_ema50)} · EMA200 {fmtPrice(data.nifty_ema200)}
        {data.vix != null && ` · India VIX ${data.vix.toFixed(2)}${data.high_vix ? " (high)" : ""}`} · as of {fmtDate(data.as_of)}
      </span>
      <span className="text-xs text-ink/80">{MEANING[r]}</span>
    </div>
  );
}
