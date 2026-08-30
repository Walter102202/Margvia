import assert from "node:assert/strict";

import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, test, vi } from "vitest";

import IncidentInterventionThread from "./IncidentInterventionThread";

const mocks = vi.hoisted(() => ({
  mutate: vi.fn(),
  submitIncidentMessage: vi.fn().mockResolvedValue({}),
  confirmGoalAmendment: vi.fn().mockResolvedValue({}),
  declineGoalAmendment: vi.fn().mockResolvedValue({}),
}));

vi.mock("@/lib/api", () => ({
  api: {
    submitIncidentMessage: mocks.submitIncidentMessage,
    confirmGoalAmendment: mocks.confirmGoalAmendment,
    declineGoalAmendment: mocks.declineGoalAmendment,
  },
  useIncident: () => ({
    data: { incident_id: "inc_hair_oil", goal_version: 1, _version: 4 },
  }),
  useIncidentThread: () => ({
    data: {
      incident_id: "inc_hair_oil",
      requests: [
        {
          intervention_request_id: "ireq_1",
          reason: "POLICY_BLOCKED",
          reason_codes: ["STOCKOUT_RISK_LIMIT"],
          evaluated_values: {},
          allowed_directives: ["AMEND_GOAL_CONTRACT"],
          status: "OPEN",
          created_at: "2026-08-24T00:00:00Z",
          _version: 1,
        },
      ],
      instructions: [
        {
          merchant_instruction_id: "minst_rejected",
          source_text: "Request the restock now.",
          status: "REJECTED_POLICY",
          directive: null,
          result_refs: {},
          validation_errors: [],
          created_at: "2026-08-24T00:01:00Z",
          compiled_at: "2026-08-24T00:01:01Z",
          _version: 3,
        },
        {
          merchant_instruction_id: "minst_applied",
          source_text: "Baja los precios.",
          status: "APPLIED",
          directive: {
            kind: "REQUEST_REPLAN",
            scope: "CURRENT_INCIDENT_NEXT_RUN",
            preferred_tools: ["update_product_price"],
            excluded_tools: [],
          },
          result_refs: {
            agent_run_id: "run_guidance",
            selected_plan_id: "plan_price",
            plan_ids: ["plan_price"],
            reason_codes: [],
          },
          decision_outcome: {
            status: "ACTED",
            summary:
              "Margvia reconsidered this decision using your instruction and selected a plan to adjust the product price.",
            workflow_run_id: "run_guidance",
            selected_plan_id: "plan_price",
            selected_tools: ["update_product_price"],
            reason_codes: [],
            decision_id: "inc_hair_oil",
          },
          validation_errors: [],
          created_at: "2026-08-24T00:02:00Z",
          compiled_at: "2026-08-24T00:02:01Z",
          _version: 6,
        },
      ],
      amendments: [
        {
          goal_amendment_id: "gamend_1",
          goal_id: "goal_1",
          base_goal_version: 1,
          proposed_goal_version: 2,
          before_value: 0.1,
          after_value: 0.25,
          effect: "RELAXATION",
          status: "AWAITING_CONFIRMATION",
          expected_goal_store_version: 7,
          horizon_preserved: true,
          baseline_preserved: true,
          change: {
            type: "SET_CONSTRAINT_VALUE",
            constraint_path: "risk_constraints.maximum_stockout_probability_after_action",
            new_value: 0.25,
          },
          _version: 1,
        },
      ],
      goal_revisions: [],
      turns: [],
      goal_comparisons: [],
      active_instruction_id: null,
      can_submit: true,
      allowed_directives: ["EXECUTE_ACTION", "REQUEST_EXPLANATION"],
    },
    error: undefined,
    mutate: mocks.mutate,
  }),
}));

afterEach(() => {
  cleanup();
  mocks.mutate.mockReset();
  mocks.submitIncidentMessage.mockClear();
  mocks.confirmGoalAmendment.mockClear();
  mocks.declineGoalAmendment.mockClear();
});

test("submits an instruction and keeps a goal change behind confirmation", async () => {
  const user = userEvent.setup();
  render(<IncidentInterventionThread incidentId="inc_hair_oil" />);

  assert.ok(
    screen.getByText(
      "Margvia reconsidered this decision using your instruction and selected a plan to adjust the product price.",
    ),
  );
  assert.equal(
    screen.getByRole("link", { name: "View updated decision" }).getAttribute("href"),
    "/console/decisions/inc_hair_oil#decision-result",
  );

  await user.type(
    screen.getByLabelText("Tell Margvia what to do"),
    "Allow restocking for this goal",
  );
  await user.click(screen.getByRole("button", { name: "Send instruction" }));

  assert.equal(mocks.submitIncidentMessage.mock.calls.length, 1);
  assert.equal(
    mocks.submitIncidentMessage.mock.calls[0]?.[1].intervention_request_id,
    "ireq_1",
  );
  assert.equal(
    mocks.submitIncidentMessage.mock.calls[0]?.[1].parent_instruction_id,
    "minst_rejected",
  );
  const firstKey = mocks.submitIncidentMessage.mock.calls[0]?.[1].idempotency_key;
  await user.type(screen.getByLabelText("Tell Margvia what to do"), "Why was it blocked?");
  await user.click(screen.getByRole("button", { name: "Send instruction" }));
  const secondKey = mocks.submitIncidentMessage.mock.calls[1]?.[1].idempotency_key;
  assert.notEqual(secondKey, firstKey);
  assert.ok(screen.getByText("This changes the goal you confirmed."));
  assert.ok(screen.getByText("Goal version 1 → 2"));
  assert.ok(screen.getByText("The horizon and no-action baseline will not change."));

  await user.click(screen.getByRole("button", { name: "Confirm goal change" }));

  assert.equal(mocks.confirmGoalAmendment.mock.calls[0]?.[1], "gamend_1");
  assert.ok(mocks.mutate.mock.calls.length >= 2);
});
