import type { Metadata } from "next";

import DecisionsWorkspace from "@/components/console/DecisionsWorkspace";

export const metadata: Metadata = {
  title: "Decision",
  description: "The complete business story behind one Margvia decision.",
};

export default async function DecisionPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <DecisionsWorkspace key={id} selectedDecisionId={id} />;
}
