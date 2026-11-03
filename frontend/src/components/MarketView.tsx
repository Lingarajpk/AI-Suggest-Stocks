"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Search } from "lucide-react";
import { useHealth, useMarket } from "@/lib/api";
import { changeColor, fmtCompact, fmtPct, fmtPrice, fmtTime } from "@/lib/format";
import type { MarketRow } from "@/lib/types";
import { useQuoteStream } from "@/lib/useQuoteStream";
import { AppHeader } from "./AppHeader";
import { Disclaimer } from "./Disclaimer";
import { StatusNotices } from "./StatusNotices";
import { Panel, SkeletonRows } from "./ui";

type Tab = "up" | "down" | "all";
type SortKey = "symbol" | "price" | "change_pct" | "value_cr";
const MIN_VALUE = [
  { label: "Any", value: 0 },
  { label: "₹1 Cr+", value: 1 },
  { label: "₹10 Cr+", value: 10 },
  { label: "₹100 Cr+", value: 100 },
];
const PAGE = 100;

function Breadth({ up, down, flat }: { up: number; down: number; flat: number }) {
  const total = up + down + flat || 1;
  return (
    <div>
      <div className="flex h-2.5 overflow-hidden rounded-full bg-line">
        <div className="bg-bull" style={{ width: `${(100 * up) / total}%` }} />
        <div className="bg-muted/40" style={{ width: `${(100 * flat) / total}%` }} />
        <div className="bg-bear" style={{ width: `${(100 * down) / total}%` }} />
      </div>
      <div className="mt-2 flex flex-wrap justify-between gap-2 text-sm">
        <span className="text-bull">
          ▲ {up.toLocaleString("en-IN")} going up ({((100 * up) / total).toFixed(0)}%)
        </span>
        <span className="text-muted">{flat} unchanged</span>
        <span className="text-bear">
          ▼ {down.toLocaleString("en-IN")} going down ({((100 * down) / total).toFixed(0)}%)
        </span>
      </div>
    </div>
  );
}

function DayRange({ r }: { r: MarketRow }) {
  if (r.low == null || r.high == null || r.high <= r.low) return <span className="text-faint">—</span>;
  const pos = Math.min(100, Math.max(0, ((r.price - r.low) / (r.high - r.low)) * 100));
  return (
    <div className="relative h-1.5 w-20 rounded-full bg-line" title={`Low ${fmtPrice(r.low)} · High ${fmtPrice(r.high)}`}>
      <div className="absolute top-1/2 size-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-ink" style={{ left: `${pos}%` }} />
    </div>
  );
}

export function MarketView() {
  const health = useHealth();
  const stream = useQuoteStream();
  const { data, error, isLoading } = useMarket();
  const [tab, setTab] = useState<Tab>("up");
  const [query, setQuery] = useState("");
  const [minValue, setMinValue] = useState(1);
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 } | null>(null);
  const [shown, setShown] = useState(PAGE);

  const rows = useMemo(() => {
    const q = query.trim().toUpperCase();
    let list = (data?.rows ?? []).filter(
      (r) => r.value_cr >= minValue && (!q || r.symbol.includes(q) || r.name.toUpperCase().includes(q)),
    );
    if (tab === "up") list = list.filter((r) => (r.change_pct ?? 0) > 0);
    if (tab === "down") list = list.filter((r) => (r.change_pct ?? 0) < 0);
    const s = sort ?? { key: "change_pct" as SortKey, dir: (tab === "down" ? 1 : -1) as 1 | -1 };
    const val = (r: MarketRow) => (s.key === "symbol" ? r.symbol : (r[s.key] ?? -Infinity));
    return [...list].sort((a, b) => (val(a) > val(b) ? s.dir : val(a) < val(b) ? -s.dir : 0));
  }, [data, tab, query, minValue, sort]);

  const header = (key: SortKey, label: string, right = true) => {
    const active = sort?.key === key;
    return (
      <th className={`py-2 font-medium ${right ? "text-right" : ""}`}>
        <button
          onClick={() => setSort({ key, dir: active && sort.dir === -1 ? 1 : -1 })}
          className={`inline-flex items-center gap-1 hover:text-ink ${active ? "text-ink" : ""}`}
        >
          {label}
          {active && (sort.dir === -1 ? <ArrowDown className="size-3" /> : <ArrowUp className="size-3" />)}
        </button>
      </th>
    );
  };

  const tabBtn = (t: Tab, label: string, cls: string) => (
    <button
      onClick={() => {
        setTab(t);
        setSort(null);
        setShown(PAGE);
      }}
      className={`rounded-md px-3 py-1.5 text-xs font-semibold ${tab === t ? `${cls} bg-panel-2` : "text-muted hover:text-ink"}`}
    >
      {label}
    </button>
  );

  return (
    <>
      <AppHeader health={health.data} healthError={health.error} stream={stream.status} lastUpdate={stream.lastUpdate} alerts={stream.alerts} latestAlert={stream.latestAlert} />
      <main className="mx-auto w-full min-w-0 max-w-[1400px] space-y-5 px-4 py-5 sm:px-6">
        <StatusNotices health={health.data} healthError={health.error} streamError={stream.error} />
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">All NSE stocks</h1>
            <p className="text-sm text-muted">
              {data ? `${data.quoted.toLocaleString("en-IN")} listed shares (EQ & BE series)` : "Loading…"} · live prices, refreshed every 30 seconds
            </p>
          </div>
          {data && (
            <p className="text-xs text-faint">
              {data.session === "open" ? "Market open" : "Market closed — last prices"} · updated {fmtTime(data.generated_at)}
            </p>
          )}
        </div>

        {error ? (
          <div className="rounded-xl border border-bear/30 bg-bear/5 px-4 py-3 text-sm text-bear">
            {error.status === 401 ? "Connect Upstox to see the whole market." : error.message}
          </div>
        ) : (
          <>
            {data && (
              <Panel title="Market breadth">
                <Breadth up={data.advancing} down={data.declining} flat={data.unchanged} />
              </Panel>
            )}

            <Panel>
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <div className="flex rounded-lg border border-line p-0.5">
                  {tabBtn("up", "▲ Going up", "text-bull")}
                  {tabBtn("down", "▼ Going down", "text-bear")}
                  {tabBtn("all", "All", "text-ink")}
                </div>
                <label className="flex items-center gap-2 rounded-md border border-line bg-panel-2 px-2 py-1.5 focus-within:border-accent">
                  <Search className="size-3.5 text-faint" />
                  <input
                    value={query}
                    onChange={(e) => {
                      setQuery(e.target.value);
                      setShown(PAGE);
                    }}
                    placeholder="Search any NSE stock"
                    className="w-44 bg-transparent text-xs outline-none placeholder:text-faint"
                  />
                </label>
                <label className="flex items-center gap-1.5 text-xs text-muted" title="Value traded today (price × volume). Filters out thinly traded stocks.">
                  Traded today
                  <select
                    value={minValue}
                    onChange={(e) => setMinValue(Number(e.target.value))}
                    className="rounded-md border border-line bg-panel-2 px-2 py-1.5 text-xs text-ink outline-none focus:border-accent"
                  >
                    {MIN_VALUE.map((m) => (
                      <option key={m.value} value={m.value}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                </label>
                <span className="ml-auto text-xs text-faint">{rows.length.toLocaleString("en-IN")} stocks</span>
              </div>

              {isLoading && !data ? (
                <SkeletonRows rows={10} />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[760px] text-sm">
                    <thead>
                      <tr className="border-b border-line text-left text-xs text-muted">
                        <th className="w-10 py-2 font-medium">#</th>
                        {header("symbol", "Stock", false)}
                        {header("price", "Price")}
                        <th className="py-2 text-right font-medium">Change</th>
                        {header("change_pct", "Change %")}
                        <th className="py-2 pl-6 font-medium">Day range</th>
                        <th className="py-2 text-right font-medium">Volume</th>
                        {header("value_cr", "Value ₹Cr")}
                      </tr>
                    </thead>
                    <tbody>
                      {rows.slice(0, shown).map((r, i) => (
                        <tr key={r.symbol} className="border-b border-line/60 hover:bg-panel-2/60">
                          <td className="py-2 text-xs text-faint">{i + 1}</td>
                          <td className="py-2">
                            <Link href={`/stock/${encodeURIComponent(r.symbol)}?tf=15m`} className="font-medium hover:text-accent">
                              {r.symbol}
                            </Link>
                            <p className="max-w-[260px] truncate text-xs text-faint">{r.name}</p>
                          </td>
                          <td className="tabular py-2 text-right">{fmtPrice(r.price)}</td>
                          <td className={`tabular py-2 text-right text-xs ${changeColor(r.change)}`}>
                            {r.change == null ? "—" : `${r.change > 0 ? "+" : ""}${r.change.toFixed(2)}`}
                          </td>
                          <td className={`tabular py-2 text-right font-semibold ${changeColor(r.change_pct)}`}>{fmtPct(r.change_pct)}</td>
                          <td className="py-2 pl-6">
                            <DayRange r={r} />
                          </td>
                          <td className="tabular py-2 text-right text-xs text-muted">{fmtCompact(r.volume)}</td>
                          <td className="tabular py-2 text-right text-xs text-muted">{r.value_cr.toLocaleString("en-IN", { maximumFractionDigits: 1 })}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {rows.length > shown && (
                    <button onClick={() => setShown((n) => n + PAGE * 5)} className="mt-3 w-full rounded-md border border-line py-2 text-xs text-muted hover:text-ink">
                      Show more ({(rows.length - shown).toLocaleString("en-IN")} remaining)
                    </button>
                  )}
                  {!rows.length && <p className="py-8 text-center text-sm text-faint">No stocks match these filters.</p>}
                </div>
              )}
              <p className="mt-3 text-[11px] text-faint">
                Actual price changes vs yesterday&apos;s close from Upstox quotes — not predictions. Click any stock for its chart, signals and exits.
              </p>
            </Panel>
          </>
        )}
      </main>
      <Disclaimer />
    </>
  );
}
