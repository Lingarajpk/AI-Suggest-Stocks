import type { Metadata } from "next";
import { Dashboard } from "@/components/Dashboard";

export const metadata: Metadata = { title: "Zoiko Mobile" };

export default function DashboardPage() {
  return <Dashboard />;
}
