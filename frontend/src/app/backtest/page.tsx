import type { Metadata } from "next";
import { BacktestView } from "@/components/BacktestView";

export const metadata: Metadata = { title: "Backtest — AI Stock" };

export default function BacktestPage() {
  return <BacktestView />;
}
