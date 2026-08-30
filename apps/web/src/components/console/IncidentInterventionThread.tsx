"use client";

import Link from "next/link";
import { useId, useRef, useState } from "react";

import { api, useIncident, useIncidentThread } from "@/lib/api";
import type { GoalAmendment, MerchantInstruction } from "@/lib/types";

const STATUS_COPY: Record<string, string> = {
  RECEIVED: "Message received",
  COMPILING: "Understanding your instruction",
  VALIDATED: "Instruction checked",
  QUEUED: "Ready to continue",
  PROCESSING: "Margvia is working on it",
  APPLIED: "Instruction applied",
  AWAITING_CONFIRMATION: "Waiting for your confirmation",
  DECLINED: "Goal change declined",
  NEEDS_CLARIFICATION: "One detail is needed",
  REJECTED_POLICY: "Stopped by your goal rules",
  REJECTED_AUDIT: "Stopped by the safety review",
  REJECTED_STATE: "The situation changed before this could run",
  STALE_VERSION: "The goal changed before this could run",
  FAILED: "This instruction could not finish",
};

const REASON_COPY: Record<string, string> = {
  PRICE_CHANGE_LIMIT: "The requested price change is larger than this goal allows.",
  TOOL_NOT_ALLOWED: "This action is not allowed by the current goal.",
  CONFIDENCE_BELOW_MINIMUM: "The plan is less certain than this goal permits.",
  STOCKOUT_RISK_LIMIT: "The action would leave too much stockout risk.",
  INCIDENT_BUSY: "Another instruction is already changing this situation.",
  STALE_GOAL_VERSION: "The goal changed. Review the latest version before continuing.",
};

function readable(value: string): string {
  return value
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/(^|\s)\S/g, (letter) => letter.toUpperCase());
}

function constraintLabel(path: unknown): string {
  const labels: Record<string, string> = {
    "risk_constraints.maximum_stockout_probability_after_action":
      "Maximum stockout risk after an action",
    "risk_constraints.maximum_price_change_pct_per_action":
      "Maximum price change per action",
    "risk_constraints.minimum_plan_confidence": "Minimum plan confidence",
    "hard_constraints.minimum_gross_margin_pct": "Minimum gross margin",
    "hard_constraints.maximum_marketing_spend": "Maximum marketing spend",
  };
  return labels[String(path)] ?? readable(String(path).split(".").at(-1) ?? "Goal rule");
}

function valueLabel(value: unknown, path: unknown): string {
  if (typeof value !== "number") {
    if (Array.isArray(value)) return value.map((item) => readable(String(item))).join(", ");
    return String(value ?? "—");
  }
  const field = String(path);
  if (/pct|probability|confidence|margin|discount/.test(field)) {
    return `${Math.round(value * 100)}%`;
  }
  if (/spend|downside/.test(field)) return `$${value.toFixed(2)}`;
  return String(value);
}

function InstructionResult({ instruction }: { instruction: MerchantInstruction }) {
  const codes = new Set<string>();
  for (const error of instruction.validation_errors ?? []) codes.add(error.code);
  const resultCodes = instruction.result_refs?.reason_codes;
  if (Array.isArray(resultCodes)) {
    for (const code of resultCodes) codes.add(String(code));
  }
  return (
    <li className="relative border-l border-line pl-5">
      <span className="absolute -left-1.5 top-1.5 size-3 rotate-45 border border-brass bg-paper" />
      <p className="text-sm text-ink">{instruction.source_text}</p>
      <p className="mt-1 font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
        {STATUS_COPY[instruction.status] ?? readable(instruction.status)}
      </p>
      {instruction.decision_outcome ? (
        <div className="mt-3 border-l-2 border-brass pl-3">
          <p className="text-sm leading-relaxed text-ink">
            {instruction.decision_outcome.summary}
          </p>
          <Link
            href={`/console/decisions/${encodeURIComponent(instruction.decision_outcome.decision_id)}#decision-result`}
            aria-label="View updated decision"
            className="mt-2 inline-block font-mono text-[10px] uppercase tracking-[0.12em] text-brass underline underline-offset-4 hover:text-ink"
          >
            View updated decision →
          </Link>
        </div>
      ) : null}
      {[...codes].map((code) => (
        <p key={code} className="mt-2 border-l-2 border-[#8a3b2e] pl-3 text-sm text-moss">
          {REASON_COPY[code] ?? readable(code)}
        </p>
      ))}
    </li>
  );
}

function GoalChange({
  amendment,
  pending,
  onConfirm,
  onDecline,
}: {
  amendment: GoalAmendment;
  pending: boolean;
  onConfirm: () => Promise<void>;
  onDecline: () => Promise<void>;
}) {
  const path = amendment.change.constraint_path ?? amendment.change.tool;
  const awaiting = amendment.status === "AWAITING_CONFIRMATION";
  return (
    <section className="border border-brass/60 bg-linen p-4" aria-label="Proposed goal change">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-brass">
            Goal boundary
          </p>
          <h3 className="mt-1 font-display text-xl font-medium text-ink">
            This changes the goal you confirmed.
          </h3>
        </div>
        <span className="border border-line bg-paper px-2 py-1 font-mono text-[10px] text-moss">
          Goal version {amendment.base_goal_version} → {amendment.proposed_goal_version}
        </span>
      </div>
      <div className="mt-4 grid border-y border-line sm:grid-cols-[1fr_auto_1fr]">
        <div className="py-3 sm:pr-4">
          <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">Before</p>
          <p className="mt-1 text-lg font-medium text-ink">
            {valueLabel(amendment.before_value, path)}
          </p>
        </div>
        <div className="hidden w-px bg-line sm:block" />
        <div className="py-3 sm:pl-4">
          <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">After</p>
          <p className="mt-1 text-lg font-medium text-ink">
            {valueLabel(amendment.after_value, path)}
          </p>
        </div>
      </div>
      <p className="mt-3 text-sm font-medium text-ink">{constraintLabel(path)}</p>
      <p className="mt-1 text-sm text-moss">
        {amendment.effect === "RELAXATION"
          ? "This relaxes a rule that previously limited Margvia's choices."
          : "This narrows what Margvia may do."}
      </p>
      <p className="mt-2 text-sm text-moss">
        The horizon and no-action baseline will not change.
      </p>
      {awaiting ? (
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void onConfirm()}
            disabled={pending}
            className="bg-ink px-4 py-2 text-sm font-medium text-paper disabled:opacity-50"
          >
            Confirm goal change
          </button>
          <button
            type="button"
            onClick={() => void onDecline()}
            disabled={pending}
            className="border border-line bg-paper px-4 py-2 text-sm text-ink disabled:opacity-50"
          >
            Keep current goal
          </button>
        </div>
      ) : (
        <p className="mt-4 font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
          {readable(amendment.status)}
        </p>
      )}
    </section>
  );
}

export default function IncidentInterventionThread({ incidentId }: { incidentId: string }) {
  const thread = useIncidentThread(incidentId);
  const incident = useIncident(incidentId);
  const idempotencyToken = useId();
  const submissionSequence = useRef(0);
  const [sourceText, setSourceText] = useState("");
  const [pending, setPending] = useState<"message" | "confirm" | "decline" | null>(null);
  const [feedback, setFeedback] = useState("");

  const submit = async () => {
    const text = sourceText.trim();
    if (!text || !incident.data?._version) return;
    const request = thread.data?.requests.find((item) =>
      ["OPEN", "PENDING_CONFIRMATION"].includes(item.status),
    );
    const parent = [...(thread.data?.instructions ?? [])]
      .reverse()
      .find((item) =>
        [
          "NEEDS_CLARIFICATION",
          "REJECTED_POLICY",
          "REJECTED_AUDIT",
          "REJECTED_STATE",
          "STALE_VERSION",
        ].includes(item.status),
      );
    setPending("message");
    setFeedback("");
    try {
      await api.submitIncidentMessage(incidentId, {
        source_text: text,
        expected_incident_version: incident.data._version,
        expected_goal_version: incident.data.goal_version,
        idempotency_key: `console-${incidentId}-${idempotencyToken}-${submissionSequence.current}`,
        intervention_request_id: request?.intervention_request_id,
        parent_instruction_id: parent?.merchant_instruction_id,
        channel: "console",
      });
      submissionSequence.current += 1;
      setSourceText("");
      setFeedback("Instruction sent. Margvia is checking it now.");
      await thread.mutate();
    } catch {
      setFeedback("The instruction was not sent. Refresh this decision and try again.");
    } finally {
      setPending(null);
    }
  };

  const confirm = async (amendment: GoalAmendment) => {
    if (!amendment._version) return;
    setPending("confirm");
    try {
      await api.confirmGoalAmendment(amendment.goal_id, amendment.goal_amendment_id, {
        expected_goal_store_version: amendment.expected_goal_store_version,
        expected_goal_version: amendment.base_goal_version,
        expected_amendment_version: amendment._version,
      });
      setFeedback("Goal change confirmed. Margvia is reevaluating the current situation.");
      await thread.mutate();
    } finally {
      setPending(null);
    }
  };

  const decline = async (amendment: GoalAmendment) => {
    if (!amendment._version) return;
    setPending("decline");
    try {
      await api.declineGoalAmendment(amendment.goal_id, amendment.goal_amendment_id, {
        expected_amendment_version: amendment._version,
      });
      setFeedback("The current goal stays unchanged.");
      await thread.mutate();
    } finally {
      setPending(null);
    }
  };

  if (!thread.data) {
    return thread.error ? (
      <section className="mt-5 border border-line bg-linen p-4 text-sm text-moss">
        This decision channel is temporarily unavailable.
      </section>
    ) : (
      <section className="mt-5 border border-line bg-linen p-4 text-sm text-moss">
        Loading your decision channel…
      </section>
    );
  }

  const openRequest = thread.data.requests.find((item) =>
    ["OPEN", "PENDING_CONFIRMATION"].includes(item.status),
  );
  const locked = Boolean(thread.data.active_instruction_id) || pending !== null;

  return (
    <section className="mt-6 border-y border-line py-5" aria-labelledby={`intervene-${incidentId}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-brass">
            Decision channel
          </p>
          <h2 id={`intervene-${incidentId}`} className="mt-1 font-display text-2xl text-ink">
            Your say in this decision
          </h2>
        </div>
        {openRequest && (
          <span className="border border-brass/50 bg-linen px-2 py-1 text-xs text-ink">
            Margvia is waiting for you
          </span>
        )}
      </div>
      <p className="mt-2 max-w-2xl text-sm text-moss">
        Give one concrete instruction. Margvia will interpret it, then the same goal rules,
        policy checks and safety review decide what can run.
      </p>

      {openRequest && (
        <div className="mt-4 border-l-2 border-brass bg-linen px-4 py-3">
          <p className="text-sm font-medium text-ink">Margvia stopped before making a change.</p>
          <p className="mt-1 text-sm text-moss">
            {openRequest.reason_codes.map((code) => REASON_COPY[code] ?? readable(code)).join(" ") ||
              "Review the evidence below, then tell Margvia how to proceed."}
          </p>
        </div>
      )}

      {thread.data.instructions.length > 0 && (
        <ol className="mt-5 flex flex-col gap-4" aria-label="Instruction history">
          {thread.data.instructions.map((instruction) => (
            <InstructionResult
              key={instruction.merchant_instruction_id}
              instruction={instruction}
            />
          ))}
        </ol>
      )}

      <div className="mt-5 flex flex-col gap-4">
        {thread.data.amendments.map((amendment) => (
          <GoalChange
            key={amendment.goal_amendment_id}
            amendment={amendment}
            pending={pending !== null}
            onConfirm={() => confirm(amendment)}
            onDecline={() => decline(amendment)}
          />
        ))}
      </div>

      <form
        className="mt-5 grid gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <label htmlFor={`instruction-${incidentId}`} className="text-sm font-medium text-ink">
          Tell Margvia what to do
        </label>
        <textarea
          id={`instruction-${incidentId}`}
          value={sourceText}
          onChange={(event) => setSourceText(event.target.value)}
          disabled={!thread.data.can_submit || locked}
          rows={3}
          maxLength={2000}
          placeholder="Example: Request 20 Hair Oil units with a two-day lead time."
          className="resize-y border border-line bg-paper px-3 py-2 text-sm text-ink placeholder:text-moss/70 disabled:bg-linen disabled:opacity-70"
        />
        <div className="flex items-center justify-between gap-3">
          <p className="text-xs text-moss">
            Your instruction never bypasses the goal or policy gate.
          </p>
          <button
            type="submit"
            disabled={!sourceText.trim() || !thread.data.can_submit || locked}
            className="bg-ink px-4 py-2 text-sm font-medium text-paper disabled:opacity-40"
          >
            {pending === "message" ? "Sending…" : "Send instruction"}
          </button>
        </div>
      </form>
      <p className="mt-3 text-sm text-moss" aria-live="polite">
        {feedback}
      </p>
    </section>
  );
}
