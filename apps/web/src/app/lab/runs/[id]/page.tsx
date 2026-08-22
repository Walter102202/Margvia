import type { Metadata } from "next";

import RunView from "@/components/lab/RunView";

export const metadata: Metadata = {
  title: "Scenario run",
  description: "Follow a Margvia business decision from activity through measured result.",
};

export default async function ScenarioRunPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <RunView runId={id} />;
}
