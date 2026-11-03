import type { Metadata } from "next";
import { BacktestView } from "@/components/BacktestView";

export const metadata: Metadata = { title: "Zoiko Mobile" };

export default function BacktestPage() {
  return <BacktestView />;
}
