import type { Metadata } from "next";
import { PaperTrading } from "@/components/PaperTrading";

export const metadata: Metadata = { title: "Zoiko Mobile" };

export default function PaperPage() {
  return <PaperTrading />;
}
