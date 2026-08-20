import type { Metadata } from "next";

import GoalWorkbench from "@/components/console/GoalWorkbench";

export const metadata: Metadata = {
  title: "Goal",
  description:
    "Create a goal from a natural-language objective, review the compiled contract, and activate, pause, resume or cancel it.",
};

export default function GoalPage() {
  return <GoalWorkbench />;
}
