"use client";

import Link from "next/link";
import { Ban, TrendingDown, TrendingUp } from "lucide-react";
import { useToday } from "@/lib/api";
import { changeColor, fmtPct, fmtPrice, fmtTime } from "@/lib/format";
import type { Quote, TodayItem } from "@/lib/types";
import { Panel, ScoreBar, SkeletonRows } from "./ui";

function FactorChips({ item }: { item: TodayItem }) {
  return (
    <div className="mt-2 flex flex-wrap gap-1">
      {item.factors
        .filter((f) => f.available)
        .map((f) => {
          const pct = f.points / f.max;
          return (
            <span
              key={f.key}
              title={f.detail}
              className={`tabular rounded px-1.5 py-0.5 text-[10px] ring-1 ${pct >= 0.6 ? "text-bull ring-bull/30" : pct <= 0.4 ? "text-bear ring-bear/30" : "text-muted ring-line"}`}
            >
              {f.name.split(" ")[0]} {f.points.toFixed(0)}/{f.max}
            </span>
          );
        })}
    </div>
  );
}

function Row({ item, quote, kind }: { item: TodayItem; quote: Quote | null; kind: "up" | "down" | "blocked" }) {
  const q = quote ?? item.quote;
  const sc = item.scenario;
  const t = item.trades;
  return (
    <li className="rounded-lg border border-line bg-panel-2/50 p-3">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <Link href={`/stock/${item.instrument.symbol}`} className="font-semibold hover:text-accent">
            {item.instrument.symbol}
          </Link>
          <span className="ml-2 text-xs text-faint">{item.instrument.sector}</span>
          <p className="text-xs text-muted">
            {item.daily_signal} (daily){item.intraday_signal && ` · 15m: ${item.intraday_signal}`}
          </p>
        </div>
        <div className="text-right">
          <p className="tabular font-semibold">{fmtPrice(q?.last_price ?? item.last_close)}</p>
          <p className={`tabular text-xs ${changeColor(q?.change_pct)}`}>{fmtPct(q?.change_pct)} today</p>
        </div>
      </div>
      <div className="mt-2 flex items-center justify-between text-xs text-muted">
        Signal strength <ScoreBar score={item.daily_score} />
      </div>
      <FactorChips item={item} />
      {kind === "blocked" ? (
        <p className="mt-2 text-xs text-warn">NO TRADE: {item.no_trade_reasons.join("; ")}</p>
      ) : sc ? (
        <p className="tabular mt-2 text-xs">
          <span className="text-muted">Entry </span>
          {fmtPrice(sc.entry_low)}–{fmtPrice(sc.entry_high)}
          <span className="text-muted"> · Stop </span>
          <span className="text-bear">{fmtPrice(sc.stop_loss)}</span>
          <span className="text-muted"> · T1 </span>
          <span className="text-bull">{fmtPrice(sc.target)}</span>
          {sc.target2 != null && (
            <>
              <span className="text-muted"> · T2 </span>
              <span className="text-bull">{fmtPrice(sc.target2)}</span>
            </>
          )}
        </p>
      ) : (
        kind === "down" && <p className="mt-2 text-xs text-muted">Avoid new buys / consider exiting longs (no overnight shorts).</p>
      )}
      {t && t.count > 0 && kind !== "down" && (
        <p className="mt-1.5 text-[11px] text-faint">
          This stock&apos;s past BUY trades (daily, in-sample): {t.count} · {t.win_rate}% profitable · avg {fmtPct(t.avg_pnl_pct)} after costs
        </p>
      )}
    </li>
  );
}

export function TodayOutlook({ quotes }: { quotes: Record<string, Quote> }) {
  const { data, error, isLoading } = useToday();

  const header = (
    <span className="flex flex-wrap items-baseline gap-x-2">
      Today&apos;s outlook
      <span className="text-xs font-normal text-muted">
        multi-factor confirmation · {data?.session === "open" ? "live session" : "based on the last completed day"}
        {data && ` · updated ${fmtTime(data.generated_at)}`}
      </span>
    </span>
  );

  return (
    <Panel title={header}>
      {error ? (
        <p className="text-sm text-faint">{error.status === 401 ? "Connect Upstox to see today's outlook." : `Unavailable: ${error.message}`}</p>
      ) : isLoading || !data ? (
        <SkeletonRows rows={4} />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
            <div>
              <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-bull">
                <TrendingUp className="size-4" /> BUY setups (all gates passed)
              </h3>
              {data.upside.length ? (
                <ul className="space-y-2">
                  {data.upside.map((i) => (
                    <Row key={i.instrument.symbol} item={i} quote={quotes[i.instrument.symbol] ?? null} kind="up" />
                  ))}
                </ul>
              ) : (
                <p className="rounded-lg border border-line p-3 text-sm text-muted">
                  NO TRADE — no stock has enough confirmation today. The engine is designed to wait rather than force a signal.
                </p>
              )}
            </div>
            <div>
              <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-bear">
                <TrendingDown className="size-4" /> SELL / avoid (all gates passed)
              </h3>
              {data.downside.length ? (
                <ul className="space-y-2">
                  {data.downside.map((i) => (
                    <Row key={i.instrument.symbol} item={i} quote={quotes[i.instrument.symbol] ?? null} kind="down" />
                  ))}
                </ul>
              ) : (
                <p className="rounded-lg border border-line p-3 text-sm text-muted">No confirmed SELL signals today.</p>
              )}
            </div>
          </div>
          {data.blocked.length > 0 && (
            <div className="mt-5">
              <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-warn">
                <Ban className="size-4" /> Signals blocked by NO TRADE gates
              </h3>
              <ul className="grid grid-cols-1 gap-2 md:grid-cols-2">
                {data.blocked.map((i) => (
                  <Row key={i.instrument.symbol} item={i} quote={quotes[i.instrument.symbol] ?? null} kind="blocked" />
                ))}
              </ul>
            </div>
          )}
          <p className="mt-3 text-[11px] text-faint">
            {data.method} Out of {data.considered} stocks scanned. Signal strength is not accuracy — see{" "}
            <Link href="/backtest" className="text-accent hover:underline">
              Backtest
            </Link>{" "}
            for measured out-of-sample results. Not investment advice.
          </p>
        </>
      )}
    </Panel>
  );
}
