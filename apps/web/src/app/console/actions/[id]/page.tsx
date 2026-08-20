import type { Metadata } from "next";

import ActionDetail from "@/components/console/ActionDetail";

export const metadata: Metadata = {
  title: "Action",
  description: "Immutable action-ledger record with before/after state and rollback control.",
};

export default async function ActionPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ActionDetail actionId={id} />;
}
