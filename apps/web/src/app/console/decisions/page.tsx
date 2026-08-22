import type { Metadata } from "next";

import DecisionsWorkspace from "@/components/console/DecisionsWorkspace";

export const metadata: Metadata = {
  title: "Decisions",
  description: "What Margvia is handling, why it matters and what changed.",
};

export default function DecisionsPage() {
  return <DecisionsWorkspace />;
}
