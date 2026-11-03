import type { Metadata } from "next";
import { StrategyLab } from "@/components/StrategyLab";

export const metadata: Metadata = { title: "Zoiko Mobile" };

export default function LabPage() {
  return <StrategyLab />;
}
