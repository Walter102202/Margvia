import type { Metadata } from "next";

import RunView from "@/components/lab/RunView";

/**
 * Live scenario-run view (PRD 23 controls, build plan Task 4.4).
 *
 * Params are typed manually (not via the generated `PageProps` helper)
 * because Next only adds this route to its generated route union on the next
 * dev/build type generation pass.
 */

export const metadata: Metadata = {
  title: "Scenario run",
  description: "Live developer trace of one Margvia Scenario Lab run.",
};

export default async function ScenarioRunPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <RunView runId={id} />;
}
