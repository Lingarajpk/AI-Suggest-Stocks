import type { Metadata } from "next";
import { MarketView } from "@/components/MarketView";

export const metadata: Metadata = { title: "Zoiko Mobile" };

export default function MarketPage() {
  return <MarketView />;
}
