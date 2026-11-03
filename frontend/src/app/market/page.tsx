import type { Metadata } from "next";
import { MarketView } from "@/components/MarketView";

export const metadata: Metadata = { title: "All NSE stocks — AI Stock" };

export default function MarketPage() {
  return <MarketView />;
}
