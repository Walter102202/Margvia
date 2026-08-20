import type { Metadata } from "next";

import IncidentsBoard from "@/components/console/IncidentsBoard";

export const metadata: Metadata = {
  title: "Incidents",
  description: "Live incident list with status, severity and priority filters.",
};

export default function IncidentsPage() {
  return <IncidentsBoard />;
}
