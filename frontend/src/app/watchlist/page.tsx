import type { Metadata } from "next";
import { WatchlistView } from "@/components/WatchlistView";

export const metadata: Metadata = { title: "Zoiko Mobile" };

export default function WatchlistPage() {
  return <WatchlistView />;
}
