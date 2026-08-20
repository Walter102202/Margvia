import type { Metadata } from "next";

import LabHome from "@/components/lab/LabHome";

/**
 * Scenario Lab route (PRD 23, build plan Task 4.4). Native scroll — this
 * route sits outside the (storefront) group, so Lenis never applies here.
 */

export const metadata: Metadata = {
  title: "Scenario Lab",
  description:
    "Deterministic Margvia scenarios: inject raw operational events and watch the full detector, incident, planning and verification pipeline live.",
};

export default function LabPage() {
  return <LabHome />;
}
