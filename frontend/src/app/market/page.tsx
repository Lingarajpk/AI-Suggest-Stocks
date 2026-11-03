import type { Metadata } from "next";
import { MarketBoard } from "@/components/MarketBoard";

export const metadata: Metadata = { title: "Zoiko Mobile" };

export default function MarketPage() {
  return <MarketBoard />;
}
