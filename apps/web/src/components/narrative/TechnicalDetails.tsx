import type { ReactNode } from "react";

import {
  CONTEXT_PROJECTION_COLUMNS,
  CONTEXT_PROJECTION_DROPPED_TITLE,
  CONTEXT_PROJECTION_PRINCIPLE,
  CONTEXT_PROJECTION_SECTION_TITLE,
  TRACE_STAGE_META,
  contextDropReasonLabel,
  contextProjectionOf,
  contextProjectionRows,
  formatDateTime,
  formatFloat,
  isPostRollbackRead,
  num,
  postRollbackLine,
  str,
  traceEntrySummary,
} from "@/lib/console";
import type { LooseDoc } from "@/lib/console";
import type { ContextProjection, DecisionNotification, IncidentTrace } from "@/lib/types";

import { CloudTraceLink } from "../console/primitives";

// Same attention colour as the alert tone (palette has no red token, see console.ALERT).
const REFUSED_CELL = "bg-[#8a3b2e]/10 text-[#8a3b2e]";

/**
 * "What came in vs what the model was shown" for one run — a projection over
 * the persisted ``context_projection`` (PRD 7.10): which rows are highlighted
 * comes from its ``dropped`` list, not from re-running the rules here.
 */
function ContextProjectionWindow({
  runId,
  projection,
}: {
  runId: string;
  projection: ContextProjection;
}) {
  const rows = contextProjectionRows(projection);
  return (
    <div className="flex flex-col gap-3">
      <div className="overflow-x-auto rounded-sm border border-line bg-paper">
        <table
          aria-label={`Context projection for ${runId}`}
          className="w-full border-collapse font-mono text-[11px] leading-relaxed text-ink"
        >
          <thead>
            <tr className="border-b border-line text-left text-[10px] uppercase tracking-[0.14em] text-moss">
              <th scope="col" className="px-3 py-2 font-medium">
                Field
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                {CONTEXT_PROJECTION_COLUMNS.received}
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                {CONTEXT_PROJECTION_COLUMNS.shown}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key} className="border-b border-line/60 align-top last:border-0">
                <th scope="row" className="px-3 py-1.5 text-left font-normal text-moss">
                  {row.key}
                </th>
                <td
                  data-side="received"
                  data-refused={row.refused ? "true" : "false"}
                  className={`whitespace-pre-wrap break-words px-3 py-1.5 ${row.refused ? REFUSED_CELL : ""}`}
                >
                  {row.received}
                </td>
                <td
                  data-side="shown"
                  data-placeholder={row.placeholder ? "true" : "false"}
                  className={`whitespace-pre-wrap break-words px-3 py-1.5 ${row.placeholder ? REFUSED_CELL : ""}`}
                >
                  {row.shown}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {projection.dropped.length > 0 ? (
        <ul
          aria-label={CONTEXT_PROJECTION_DROPPED_TITLE}
          className="flex flex-col gap-1 text-[12px] text-ink"
        >
          {projection.dropped.map((item, index) => (
            <li key={`${index}:${item.key}`} className="flex flex-wrap gap-x-2">
              <span className="whitespace-pre-wrap break-all font-mono text-[11px] text-[#8a3b2e]">
                {item.key}
              </span>
              <span className="text-moss">{contextDropReasonLabel(item.reason)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-[12px] text-moss">Nothing was dropped: every item passed the projection.</p>
      )}
      {projection.truncated ? (
        <p className="text-[12px] text-moss">Received values longer than 200 characters are cut here.</p>
      ) : null}
    </div>
  );
}

/**
 * Every outbound decision notice the runtime persisted on the incident
 * (`incidents.notifications`: Telegram or the console thread, sent or
 * failed), one readable row each — the proof that a decision left the
 * product. Incidents recorded before the channel existed carry no list.
 */
function MerchantNotifications({ notifications }: { notifications: DecisionNotification[] }) {
  if (notifications.length === 0) {
    return <p className="text-[12px] text-moss">No decision has left the product yet.</p>;
  }
  return (
    <ul className="flex flex-col gap-2">
      {notifications.map((notification, index) => (
        <li
          key={`${notification.kind}-${notification.at}-${index}`}
          aria-label={`notification ${index + 1}`}
          className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5"
        >
          <span className="font-mono text-[10px] text-moss/80">
            {formatDateTime(notification.at)}
          </span>
          <span className="text-[12px] text-ink">
            {traceEntrySummary({
              stage: "notification_sent",
              occurred_at: notification.at,
              artifact_type: "notification",
              artifact_id: notification.external_ref,
              data: notification as unknown as Record<string, unknown>,
              trace_id: null,
              span_id: null,
            })}
          </span>
          {notification.external_ref && (
            <span className="break-all font-mono text-[10px] text-brass">
              {notification.external_ref}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

/**
 * The verifications in one line each, the post-rollback read (PRD 9.5
 * natural experiment) under the verification it belongs to. Numbers are read
 * from the documents; the raw payload follows for the full detail.
 */
function VerificationLines({ verifications }: { verifications: LooseDoc[] }) {
  const outcomes = verifications.filter((doc) => !isPostRollbackRead(doc));
  const reads = verifications.filter(isPostRollbackRead);
  if (outcomes.length === 0 && reads.length === 0) return null;
  const readsFor = (id: string | null) =>
    reads.filter((doc) => str(doc, "source_verification_id") === id);
  const orphans = reads.filter(
    (doc) => !outcomes.some((o) => str(o, "verification_run_id") === str(doc, "source_verification_id")),
  );
  return (
    <ul className="mb-2 flex flex-col gap-1 text-[12px] text-ink">
      {outcomes.map((doc) => {
        const id = str(doc, "verification_run_id");
        const metric = str(doc, "primary_metric") ?? "metric";
        const outcome = str(doc, "outcome") ?? "pending";
        return (
          <li key={id ?? metric}>
            <span className="font-mono text-[11px] text-moss">{id}</span>{" "}
            {metric} {formatFloat(num(doc, "baseline_value"), 3)} → {formatFloat(num(doc, "observed_value"), 3)} · {outcome}
            {readsFor(id).map((read) => (
              <span key={str(read, "verification_run_id") ?? "read"} className="block pl-4 text-moss">
                {postRollbackLine(read)}
              </span>
            ))}
          </li>
        );
      })}
      {orphans.map((read) => (
        <li key={str(read, "verification_run_id") ?? "orphan"} className="text-moss">
          {postRollbackLine(read)}
        </li>
      ))}
    </ul>
  );
}

function TechnicalSection({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="border-t border-line py-4 first:border-0 first:pt-0 last:pb-0">
      <h3 className="font-display text-base font-medium text-ink">{title}</h3>
      <div className="mt-2">{children}</div>
    </section>
  );
}

function Payload({ value }: { value: unknown }) {
  const empty = Array.isArray(value) && value.length === 0;
  if (value === null || value === undefined || empty) {
    return <p className="text-[12px] text-moss">No artifacts recorded.</p>;
  }
  return (
    <div className="max-h-80 overflow-auto rounded-sm border border-line bg-paper p-3">
      <pre className="whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-ink">
        {JSON.stringify(value, null, 2)}
      </pre>
    </div>
  );
}

export default function TechnicalDetails({ evidence }: { evidence: IncidentTrace }) {
  const artifacts = evidence.artifacts;
  const selectedPlans = artifacts.plans.filter(
    (plan) => plan.selected === true || plan.status === "SELECTED",
  );
  const alternatives = artifacts.plans.filter(
    (plan) => plan.selected !== true && plan.status !== "SELECTED",
  );
  const policyChecks = artifacts.plans.map((plan) => ({
    plan_id: plan.plan_id,
    selected: plan.selected,
    policy: plan.policy ?? null,
  }));
  // Older run documents carry no projection: then there is no window at all.
  // A replan shown the same context as the planning run adds no information, so
  // identical projections collapse into the first run's table and name the reuse.
  const projections: Array<{ runId: string; projection: ContextProjection; reusedBy: string[] }> =
    [];
  for (const run of artifacts.agent_runs) {
    const projection = contextProjectionOf(run);
    const runId = str(run, "workflow_run_id");
    if (!projection || !runId) continue;
    const same = projections.find(
      (entry) => JSON.stringify(entry.projection) === JSON.stringify(projection),
    );
    if (same) same.reusedBy.push(runId);
    else projections.push({ runId, projection, reusedBy: [] });
  }

  return (
    <details className="group mt-5 border-t border-line pt-4">
      <summary className="cursor-pointer select-none font-mono text-[10px] uppercase tracking-[0.16em] text-brass hover:text-ink">
        Technical details
      </summary>
      <div className="mt-3 rounded-sm border border-line bg-linen p-4">
        <TechnicalSection title="Evidence">
          <Payload
            value={{
              incident: artifacts.incident,
              detector_runs: artifacts.detector_runs,
              signals: artifacts.signals,
              selected_plans: selectedPlans,
            }}
          />
        </TechnicalSection>

        {projections.length > 0 && (
          <TechnicalSection title={CONTEXT_PROJECTION_SECTION_TITLE}>
            <div className="flex flex-col gap-4">
              {projections.map(({ runId, projection, reusedBy }) => (
                <div key={runId} className="flex flex-col gap-2">
                  {(projections.length > 1 || reusedBy.length > 0) && (
                    <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
                      Run {runId}
                      {reusedBy.length > 0 ? ` — reused unchanged by ${reusedBy.join(", ")}` : ""}
                    </p>
                  )}
                  <ContextProjectionWindow runId={runId} projection={projection} />
                </div>
              ))}
              <p className="text-[12px] text-ink">{CONTEXT_PROJECTION_PRINCIPLE}</p>
            </div>
          </TechnicalSection>
        )}

        <TechnicalSection title="Alternatives">
          <Payload value={alternatives} />
        </TechnicalSection>

        <TechnicalSection title="Policy checks">
          <Payload value={policyChecks} />
        </TechnicalSection>

        <TechnicalSection title="Actions">
          <Payload value={artifacts.actions} />
        </TechnicalSection>

        <TechnicalSection title="Verification">
          <VerificationLines verifications={artifacts.verifications as LooseDoc[]} />
          <Payload value={artifacts.verifications} />
        </TechnicalSection>

        <TechnicalSection title={TRACE_STAGE_META.notification_sent.label}>
          <MerchantNotifications notifications={artifacts.incident.notifications ?? []} />
        </TechnicalSection>

        <TechnicalSection title="Model usage">
          <Payload
            value={{
              agent_runs: artifacts.agent_runs,
              model_calls: artifacts.model_calls,
            }}
          />
        </TechnicalSection>

        <TechnicalSection title="Raw events">
          <Payload
            value={{
              incoming: artifacts.events,
              generated_by_actions: artifacts.generated_events,
              timeline: evidence.timeline,
            }}
          />
        </TechnicalSection>

        <TechnicalSection title="Cloud Trace">
          {evidence.trace_refs.length > 0 ? (
            <ul className="flex flex-col gap-2">
              {evidence.trace_refs.map((reference) => (
                <li key={`${reference.trace_id}:${reference.artifact_id}`} className="flex flex-wrap items-center gap-2">
                  <CloudTraceLink traceId={reference.trace_id} />
                  <span className="font-mono text-[11px] text-moss">{reference.artifact_id}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[12px] text-moss">No Cloud Trace reference was recorded.</p>
          )}
        </TechnicalSection>
      </div>
    </details>
  );
}
