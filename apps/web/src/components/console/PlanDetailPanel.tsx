"use client";

/**
 * Plan detail (PRD 22.4), assembled from the incident trace artifacts: root
 * trigger and raw input events, evaluated state version, evidence, concise
 * hypothesis of the selected plan, every candidate with its simulation and
 * deterministic policy verdict (reason codes + evaluated values), model calls
 * per agent stage with token usage and estimated cost per call / run /
 * incident, before/after state per executed action, generated events with
 * their causal parent, verification outcome, rollback controls and Cloud
 * Trace deep links. Concise persisted rationales only — never chain-of-thought.
 */

import Link from "next/link";

import {
  actionStatusToneClass,
  compactValue,
  diffRows,
  formatDateTime,
  formatInt,
  formatModelCost,
  formatPct,
  formatUsd,
  formatWindow,
  groupModelCallsByRun,
  isPostRollbackRead,
  num,
  outcomeToneClass,
  postRollbackLine,
  planStatusToneClass,
  policyRows,
  rec,
  recList,
  str,
  strList,
  sumCosts,
  toNumber,
  usageOf,
} from "@/lib/console";
import type { LooseDoc } from "@/lib/console";
import type { IncidentTrace } from "@/lib/types";
import {
  Badge,
  CloudTraceLink,
  EmptyState,
  JsonDetails,
  KeyValueGrid,
  MonoId,
  Panel,
  RecordGrid,
  SectionLabel,
} from "./primitives";
import RollbackButton from "./RollbackButton";

const TH = "py-1.5 pr-3 font-normal";
const TD = "py-1.5 pr-3 align-baseline";

// ------------------------------------------------------------- root trigger

function RootTriggerSection({ trace }: { trace: IncidentTrace }) {
  const signal = trace.artifacts.signals[0] as LooseDoc | undefined;
  const selectedPlan = (trace.artifacts.plans as LooseDoc[]).find(
    (plan) => plan.selected === true,
  );
  const stateVersion =
    (signal ? num(signal, "input_state_version") : null) ??
    num(trace.artifacts.incident as unknown as LooseDoc, "input_state_version");
  const evidence =
    (signal ? rec(signal, "evidence") : null) ??
    rec(trace.artifacts.incident as unknown as LooseDoc, "evidence");

  return (
    <Panel title="Root trigger & evidence">
      <KeyValueGrid
        columns={3}
        entries={[
          ["Root trigger", <MonoId key="rt" id={trace.root_trigger_id} />],
          ["Correlation", <MonoId key="c" id={trace.correlation_id} />],
          ["State version evaluated", stateVersion === null ? "—" : `v${stateVersion}`],
        ]}
      />

      <div className="mt-4">
        <SectionLabel>Raw input events</SectionLabel>
        {trace.artifacts.events.length === 0 ? (
          <EmptyState>No raw input events resolved for this incident.</EmptyState>
        ) : (
          <ul className="flex flex-col divide-y divide-line/60">
            {(trace.artifacts.events as LooseDoc[]).map((event) => (
              <li key={str(event, "event_id") ?? compactValue(event)} className="py-2">
                <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                  <span className="text-sm text-ink">{str(event, "event_type") ?? "event"}</span>
                  <MonoId id={str(event, "event_id")} />
                  <span className="font-mono text-[10px] text-moss">
                    {formatDateTime(str(event, "occurred_at"))}
                  </span>
                  {strList(event, "entity_ids").length > 0 && (
                    <span className="font-mono text-[11px] text-moss">
                      {strList(event, "entity_ids").join(", ")}
                    </span>
                  )}
                  <CloudTraceLink traceId={str(rec(event, "trace_context") ?? undefined, "trace_id")} compact />
                </div>
                <JsonDetails label="payload" value={event.payload ?? {}} />
              </li>
            ))}
          </ul>
        )}
      </div>

      {evidence && (
        <div className="mt-4">
          <SectionLabel>Evidence</SectionLabel>
          <RecordGrid record={evidence} columns={3} />
        </div>
      )}

      {selectedPlan && (
        <div className="mt-4 border-t border-line pt-3">
          <SectionLabel>Selected hypothesis (concise rationale)</SectionLabel>
          <p className="text-sm leading-relaxed text-ink">
            {str(selectedPlan, "hypothesis") ?? "—"}
          </p>
        </div>
      )}
    </Panel>
  );
}

// ---------------------------------------------------------- candidate plans

function SimulationGrid({ simulation }: { simulation: LooseDoc }) {
  return (
    <KeyValueGrid
      columns={3}
      entries={[
        ["Expected incremental revenue", formatUsd(num(simulation, "expected_incremental_revenue"))],
        ["Expected gross margin", formatPct(num(simulation, "expected_gross_margin_pct"))],
        ["Expected marketing spend", formatUsd(num(simulation, "expected_marketing_spend"))],
        ["Stockout probability", formatPct(num(simulation, "stockout_probability"))],
        ["Expected downside", formatUsd(num(simulation, "expected_downside"))],
        ["Confidence", formatPct(num(simulation, "confidence"), 0)],
      ]}
    />
  );
}

function PolicyVerdict({ plan }: { plan: LooseDoc }) {
  const policy = rec(plan, "policy");
  if (!policy) return null;
  const allowed = policy.allowed === true;
  const reasons = strList(policy, "reason_codes");
  const rows = policyRows(policy);
  return (
    <div className="mt-3 rounded-sm border border-line bg-linen/70 p-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <SectionLabel>Policy gate</SectionLabel>
        <Badge
          toneClass={
            allowed
              ? "border-moss/50 bg-moss/10 text-moss"
              : "border-[#8a3b2e]/50 bg-[#8a3b2e]/10 text-[#8a3b2e]"
          }
        >
          {allowed ? "ALLOWED" : "REJECTED"}
        </Badge>
        {reasons.map((code) => (
          <span key={code} className="font-mono text-[11px] text-[#8a3b2e]">
            {code}
          </span>
        ))}
      </div>
      {rows.length > 0 && (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-line font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
                <th className={TH}>Rule</th>
                <th className={TH}>Limit</th>
                <th className={TH}>Evaluated value</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.rule} className="border-b border-line/60 last:border-0">
                  <td className={`${TD} font-mono text-[11px] text-ink`}>{row.rule}</td>
                  <td className={`${TD} font-mono text-[11px]`}>{row.limit}</td>
                  <td className={`${TD} font-mono text-[11px]`}>{row.observed}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function CandidatePlanCard({ plan }: { plan: LooseDoc }) {
  const simulation = rec(plan, "simulation");
  const auditFlags = recList(plan, "audit_flags");
  const rank = num(plan, "rank");
  const score = num(plan, "risk_adjusted_score");
  const status = str(plan, "status") ?? "CANDIDATE";
  const steps = recList(plan, "steps");

  return (
    <article
      className={`rounded-md border p-3 ${
        plan.selected === true ? "border-moss/60 bg-moss/5" : "border-line bg-paper"
      }`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge toneClass={planStatusToneClass(status)}>{status}</Badge>
        <MonoId id={str(plan, "plan_id")} />
        {rank !== null && (
          <span className="font-mono text-[11px] text-moss">rank #{rank}</span>
        )}
        {score !== null && (
          <span className="font-mono text-[11px] text-moss">
            risk-adjusted score {score.toFixed(2)}
          </span>
        )}
        <span className="ml-auto">
          <CloudTraceLink traceId={str(plan, "trace_id")} compact />
        </span>
      </div>

      <p className="mt-2 text-sm leading-relaxed text-ink">{str(plan, "hypothesis") ?? "—"}</p>

      {steps.length > 0 && (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-line font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
                <th className={TH}>Step</th>
                <th className={TH}>Tool</th>
                <th className={TH}>Parameters</th>
              </tr>
            </thead>
            <tbody>
              {steps.map((step) => (
                <tr key={num(step, "step") ?? compactValue(step)} className="border-b border-line/60 last:border-0">
                  <td className={`${TD} font-mono text-[11px]`}>{num(step, "step")}</td>
                  <td className={`${TD} font-mono text-[11px] text-ink`}>{str(step, "tool")}</td>
                  <td className={`${TD} font-mono text-[11px] text-moss`}>
                    {compactValue(step.parameters)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {simulation && (
        <div className="mt-3">
          <SectionLabel>Simulation</SectionLabel>
          <SimulationGrid simulation={simulation} />
        </div>
      )}

      <PolicyVerdict plan={plan} />

      {auditFlags.length > 0 && (
        <div className="mt-3">
          <SectionLabel>Risk-auditor flags</SectionLabel>
          <ul className="flex flex-col gap-1">
            {auditFlags.map((flag, index) => (
              <li key={index} className="text-[12px] text-[#8a3b2e]">
                <span className="font-mono uppercase">{str(flag, "severity") ?? "flag"}</span>
                {" · "}
                {str(flag, "concern") ?? str(flag, "reason") ?? str(flag, "detail") ?? compactValue(flag)}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
        {rec(plan, "verification") && (
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
            verify {str(rec(plan, "verification") ?? undefined, "primary_metric")} ·{" "}
            {formatWindow(
              str(rec(plan, "verification") ?? undefined, "window_type"),
              num(rec(plan, "verification") ?? undefined, "window_value"),
            )}
          </span>
        )}
      </div>
    </article>
  );
}

function CandidatePlansSection({ plans }: { plans: LooseDoc[] }) {
  const sorted = [...plans].sort((a, b) => {
    const ra = num(a, "rank");
    const rb = num(b, "rank");
    if (ra !== null && rb !== null) return ra - rb;
    if (ra !== null) return -1;
    if (rb !== null) return 1;
    return 0;
  });
  return (
    <Panel title={`Candidate plans (${plans.length})`}>
      {sorted.length === 0 ? (
        <EmptyState>No candidate plans persisted yet for this incident.</EmptyState>
      ) : (
        <div className="flex flex-col gap-3">
          {sorted.map((plan) => (
            <CandidatePlanCard key={str(plan, "plan_id") ?? compactValue(plan)} plan={plan} />
          ))}
        </div>
      )}
    </Panel>
  );
}

// -------------------------------------------------------------- model calls

function ModelCallsSection({
  modelCalls,
  agentRuns,
}: {
  modelCalls: LooseDoc[];
  agentRuns: LooseDoc[];
}) {
  const groups = groupModelCallsByRun(modelCalls);
  const incidentTotal = sumCosts(modelCalls);
  const runsById = new Map(agentRuns.map((run) => [str(run, "workflow_run_id") ?? "", run]));

  return (
    <Panel
      title="Model calls"
      aside={
        <span className="font-mono text-[11px] text-moss">
          incident total {formatModelCost(incidentTotal)} · {formatInt(modelCalls.length)} calls
        </span>
      }
    >
      {groups.length === 0 ? (
        <EmptyState>No model calls recorded for this incident.</EmptyState>
      ) : (
        <div className="flex flex-col gap-4">
          {groups.map((group) => {
            const run = runsById.get(group.workflowRunId);
            return (
              <div key={group.workflowRunId}>
                <div className="mb-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
                  <MonoId id={group.workflowRunId} label="workflow run" />
                  {run && (
                    <>
                      <Badge toneClass={actionStatusToneClass(str(run, "status"))}>
                        {str(run, "status") ?? "—"}
                      </Badge>
                      <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
                        {str(run, "trigger_type")}
                      </span>
                      <CloudTraceLink traceId={str(run, "trace_id")} compact />
                    </>
                  )}
                  <span className="ml-auto font-mono text-[11px] text-moss">
                    run total {formatModelCost(group.cost)} · {formatInt(group.totalTokens)} tokens
                  </span>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead>
                      <tr className="border-b border-line font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
                        <th className={TH}>Stage</th>
                        <th className={TH}>Model</th>
                        <th className={TH}>Template</th>
                        <th className={TH}>Latency</th>
                        <th className={TH}>Prompt</th>
                        <th className={TH}>Candidate</th>
                        <th className={TH}>Thought</th>
                        <th className={TH}>Total</th>
                        <th className={TH}>Cost</th>
                        <th className="py-1.5 font-normal">Trace</th>
                      </tr>
                    </thead>
                    <tbody>
                      {group.calls.map((call) => {
                        const usage = usageOf(call);
                        return (
                          <tr
                            key={str(call, "model_call_id") ?? compactValue(call)}
                            className="border-b border-line/60 last:border-0"
                          >
                            <td className={`${TD} text-ink`}>{str(call, "agent_stage")}</td>
                            <td className={`${TD} font-mono text-[11px]`}>{str(call, "model")}</td>
                            <td className={`${TD} font-mono text-[11px] text-moss`}>
                              {str(call, "prompt_template_id")}{" "}
                              {str(call, "prompt_template_version")}
                            </td>
                            <td className={`${TD} font-mono text-[11px]`}>
                              {formatInt(num(call, "latency_ms"))} ms
                            </td>
                            <td className={`${TD} font-mono text-[11px]`}>
                              {formatInt(usage.prompt_tokens)}
                            </td>
                            <td className={`${TD} font-mono text-[11px]`}>
                              {formatInt(usage.candidate_tokens)}
                            </td>
                            <td className={`${TD} font-mono text-[11px]`}>
                              {formatInt(usage.thought_tokens)}
                            </td>
                            <td className={`${TD} font-mono text-[11px]`}>
                              {formatInt(usage.total_tokens)}
                            </td>
                            <td className={`${TD} font-mono text-[11px] text-ink`}>
                              {formatModelCost(toNumber(call.estimated_cost_usd))}
                            </td>
                            <td className="py-1.5">
                              <CloudTraceLink traceId={str(call, "trace_id")} compact />
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------ actions

function BeforeAfterTable({ action }: { action: LooseDoc }) {
  const rows = diffRows(rec(action, "before_state"), rec(action, "after_state"));
  if (rows.length === 0) return null;
  return (
    <div className="mt-2 overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-line font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
            <th className={TH}>Field</th>
            <th className={TH}>Before</th>
            <th className={TH}>After</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className="border-b border-line/60 last:border-0">
              <td className={`${TD} font-mono text-[11px] text-ink`}>{row.key}</td>
              <td className={`${TD} font-mono text-[11px] ${row.changed ? "text-[#8a3b2e] line-through decoration-[#8a3b2e]/40" : "text-moss"}`}>
                {row.before}
              </td>
              <td className={`${TD} font-mono text-[11px] ${row.changed ? "font-medium text-moss" : "text-moss"}`}>
                {row.after}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ActionsSection({
  actions,
  generatedEvents,
  onMutate,
}: {
  actions: LooseDoc[];
  generatedEvents: LooseDoc[];
  onMutate?: () => void;
}) {
  const eventsById = new Map(
    generatedEvents.map((event) => [str(event, "event_id") ?? "", event]),
  );

  return (
    <Panel title={`Executed actions (${actions.length})`}>
      {actions.length === 0 ? (
        <EmptyState>No tool has executed for this incident.</EmptyState>
      ) : (
        <div className="flex flex-col gap-3">
          {actions.map((action) => {
            const actionId = str(action, "action_id");
            const status = str(action, "status");
            const eventIds = strList(action, "generated_event_ids");
            return (
              <article key={actionId ?? compactValue(action)} className="rounded-md border border-line p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge toneClass={actionStatusToneClass(status)}>{status ?? "—"}</Badge>
                  <span className="font-mono text-[12px] text-ink">{str(action, "tool")}</span>
                  {actionId && (
                    <Link
                      href={`/console/actions/${actionId}`}
                      className="font-mono text-[11px] text-brass underline decoration-brass/40 underline-offset-4 hover:text-ink"
                    >
                      {actionId}
                    </Link>
                  )}
                  <span className="font-mono text-[10px] text-moss">
                    {formatDateTime(str(action, "started_at"))} ·{" "}
                    {formatInt(num(action, "latency_ms"))} ms · by {str(action, "actor") ?? "agent"}
                  </span>
                  {str(action, "error_code") && (
                    <span className="font-mono text-[11px] text-[#8a3b2e]">
                      {str(action, "error_code")}
                    </span>
                  )}
                  <span className="ml-auto flex items-center gap-2">
                    <CloudTraceLink traceId={str(action, "trace_id")} compact />
                    {actionId && (
                      <RollbackButton
                        actionId={actionId}
                        disabled={status !== "SUCCESS"}
                        onDone={onMutate}
                      />
                    )}
                  </span>
                </div>

                <p className="mt-1.5 font-mono text-[11px] text-moss">
                  parameters: {compactValue(action.parameters)}
                </p>

                <BeforeAfterTable action={action} />

                {eventIds.length > 0 && (
                  <div className="mt-3">
                    <SectionLabel>Generated events</SectionLabel>
                    <ul className="flex flex-col gap-1.5">
                      {eventIds.map((eventId) => {
                        const event = eventsById.get(eventId);
                        const causation = event ? rec(event, "causation_ref") : null;
                        return (
                          <li key={eventId} className="text-[12px] text-ink">
                            <span className="font-mono text-[11px]">{eventId}</span>
                            {event && <> · {str(event, "event_type")}</>}
                            {causation && (
                              <span className="text-moss">
                                {" "}
                                ← caused by {str(causation, "artifact_type")}{" "}
                                <span className="font-mono text-[11px]">
                                  {str(causation, "artifact_id")}
                                </span>
                              </span>
                            )}
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                )}

                <JsonDetails
                  label="rollback payload & expected effect"
                  value={{
                    expected_effect: action.expected_effect ?? {},
                    rollback_payload: action.rollback_payload ?? {},
                  }}
                />
              </article>
            );
          })}
        </div>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------- verification

function VerificationSection({ verifications }: { verifications: LooseDoc[] }) {
  // The post-rollback read (PRD 9.5 natural experiment) is one line under
  // the verification whose HARMFUL verdict it explains, never its own card.
  const outcomes = verifications.filter((doc) => !isPostRollbackRead(doc));
  const reads = verifications.filter(isPostRollbackRead);
  const readsFor = (verificationId: string | null) =>
    reads.filter((doc) => str(doc, "source_verification_id") === verificationId);
  const orphanReads = reads.filter(
    (doc) =>
      !outcomes.some(
        (outcome) => str(outcome, "verification_run_id") === str(doc, "source_verification_id"),
      ),
  );
  return (
    <Panel title="Verification">
      {verifications.length === 0 ? (
        <EmptyState>No verification scheduled yet.</EmptyState>
      ) : (
        <div className="flex flex-col gap-3">
          {outcomes.map((verification) => {
            const outcome = str(verification, "outcome");
            return (
              <article
                key={str(verification, "verification_run_id") ?? compactValue(verification)}
                className="rounded-md border border-line p-3"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <Badge toneClass={outcomeToneClass(outcome)}>{outcome ?? "PENDING"}</Badge>
                  <MonoId id={str(verification, "verification_run_id")} />
                  {str(verification, "next_decision") && (
                    <span className="font-mono text-[11px] uppercase tracking-[0.14em] text-brass">
                      → {str(verification, "next_decision")}
                    </span>
                  )}
                  <span className="ml-auto">
                    <CloudTraceLink traceId={str(verification, "trace_id")} compact />
                  </span>
                </div>
                <div className="mt-2">
                  <KeyValueGrid
                    columns={3}
                    entries={[
                      ["Metric", str(verification, "primary_metric") ?? "—"],
                      ["Expected direction", str(verification, "expected_direction") ?? "—"],
                      [
                        "Success threshold",
                        num(verification, "success_threshold") === null
                          ? "—"
                          : String(num(verification, "success_threshold")),
                      ],
                      [
                        "Baseline",
                        num(verification, "baseline_value") === null
                          ? "—"
                          : String(num(verification, "baseline_value")),
                      ],
                      [
                        "Observed",
                        num(verification, "observed_value") === null
                          ? "—"
                          : String(num(verification, "observed_value")),
                      ],
                      [
                        "Window",
                        formatWindow(
                          str(verification, "window_type"),
                          num(verification, "window_value"),
                        ),
                      ],
                      ["Scheduled", formatDateTime(str(verification, "scheduled_for"))],
                      ["Evaluated", formatDateTime(str(verification, "evaluated_at"))],
                      ["Linked action", <MonoId key="a" id={str(verification, "action_id")} />],
                    ]}
                  />
                </div>
                {readsFor(str(verification, "verification_run_id")).map((read) => (
                  <p
                    key={str(read, "verification_run_id") ?? compactValue(read)}
                    className="mt-2 border-t border-line pt-2 text-[12px] text-ink"
                  >
                    {postRollbackLine(read)}
                  </p>
                ))}
              </article>
            );
          })}
          {orphanReads.map((read) => (
            <p key={str(read, "verification_run_id") ?? compactValue(read)} className="text-[12px] text-ink">
              {postRollbackLine(read)}
            </p>
          ))}
        </div>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------- export

export default function PlanDetailPanel({
  trace,
  onMutate,
}: {
  trace: IncidentTrace;
  onMutate?: () => void;
}) {
  return (
    <div className="flex flex-col gap-5">
      <RootTriggerSection trace={trace} />
      <CandidatePlansSection plans={trace.artifacts.plans as LooseDoc[]} />
      <ModelCallsSection
        modelCalls={trace.artifacts.model_calls as LooseDoc[]}
        agentRuns={trace.artifacts.agent_runs as LooseDoc[]}
      />
      <ActionsSection
        actions={trace.artifacts.actions as unknown as LooseDoc[]}
        generatedEvents={trace.artifacts.generated_events as LooseDoc[]}
        onMutate={onMutate}
      />
      <VerificationSection verifications={trace.artifacts.verifications as LooseDoc[]} />
    </div>
  );
}
