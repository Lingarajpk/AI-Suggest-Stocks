import type { Metadata } from "next";
import { StockView } from "@/components/StockView";
import type { Timeframe } from "@/lib/types";

const TIMEFRAMES: Timeframe[] = ["1m", "15m", "1h", "1d"];

export const metadata: Metadata = { title: "Zoiko Mobile" };

export default async function StockPage({ params, searchParams }: PageProps<"/stock/[symbol]">) {
  const { symbol } = await params;
  const { tf } = await searchParams;
  const initial = TIMEFRAMES.find((t) => t === tf) ?? "1d";
  return <StockView symbol={symbol.toUpperCase()} initialTimeframe={initial} />;
}
