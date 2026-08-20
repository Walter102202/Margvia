import type { Metadata } from "next";

import ConsoleDashboard from "@/components/console/ConsoleDashboard";

export const metadata: Metadata = {
  title: "Console",
  description:
    "Merchant dashboard: revenue, forecasts, margin, budget, stockout risk, autonomy status, active incidents and model cost for the active goal.",
};

export default function ConsolePage() {
  return <ConsoleDashboard />;
}
