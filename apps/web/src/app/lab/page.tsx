import type { Metadata } from "next";

import LabHome from "@/components/lab/LabHome";

export const metadata: Metadata = {
  title: "Scenario Lab",
  description:
    "Explore realistic business situations and see what Margvia decides, changes and verifies.",
};

export default function LabPage() {
  return <LabHome />;
}
