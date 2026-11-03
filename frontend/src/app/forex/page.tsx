import type { Metadata } from "next";
import { ForexDesk } from "@/components/forex/ForexDesk";

export const metadata: Metadata = { title: "Zoiko Mobile" };

export default function ForexPage() {
  return <ForexDesk />;
}
