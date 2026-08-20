"use client";

/**
 * Action ledger record (PRD 18, 22.4): the immutable audit view of one atomic
 * action — causal identifiers, actor and model version, validated parameters,
 * before/after state, expected commercial effect, constraint evaluation,
 * rollback payload, generated events and the technical trace reference — plus
 * the manual rollback control.
 */

import Link from "next/link";

import { useAction } from "@/lib/api";
import {
  actionStatusToneClass,
  compactValue,
  diffRows,
  formatDateTime,
  formatInt,
  num,
  rec,
  str,
  strList,
} from "@/lib/console";
import type { LooseDoc } from "@/lib/console";
import {
  Badge,
  CloudTraceLink,
  ErrorState,
  JsonDetails,
  KeyValueGrid,
  LoadingState,
  MonoId,
  Panel,
  RecordGrid,
  SectionLabel,
} from "./primitives";
import RollbackButton from "./RollbackButton";

const TH = "py-1.5 pr-3 font-normal";
const TD = "py-1.5 pr-3 align-baseline";

export default function ActionDetail({ actionId }: { actionId: string }) {
  const { data, error, mutate } = useAction(actionId);

  if (!data) {
    return error ? (
      <ErrorState
        error={error}
        label={error.status === 404 ? `Action ${actionId} does not exist.` : undefined}
      />
    ) : (
      <LoadingState label={`Loading action ${actionId}…`} />
    );
  }

  const action = data as unknown as LooseDoc;
  const status = str(action, "status");
  const incidentId = str(action, "incident_id");
  const rows = diffRows(rec(action, "before_state"), rec(action, "after_state"));
  const expectedEffect = rec(action, "expected_effect");
  const constraintEvaluation = rec(action, "constraint_evaluation");

  return (
    <div className="flex flex-col gap-5 pb-4">
      <nav className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
        <Link href="/console/incidents" className="text-brass underline underline-offset-4 hover:text-ink">
          incidents
        </Link>
        {incidentId && (
          <>
            {" / "}
            <Link
              href={`/console/incidents/${incidentId}`}
              className="text-brass underline underline-offset-4 hover:text-ink"
            >
              {incidentId}
            </Link>
          </>
        )}
        {" / "}
        {actionId}
      </nav>

      <Panel
        title={str(action, "tool") ?? "action"}
        aside={
          <div className="flex flex-wrap items-center gap-2">
            <Badge toneClass={actionStatusToneClass(status)}>{status ?? "—"}</Badge>
            <CloudTraceLink traceId={str(action, "trace_id")} />
            <RollbackButton
              actionId={actionId}
              disabled={status !== "SUCCESS"}
              onDone={() => void mutate()}
            />
          </div>
        }
      >
        <KeyValueGrid
          columns={3}
          entries={[
            ["Action", <MonoId key="a" id={actionId} />],
            ["Plan", <MonoId key="p" id={str(action, "plan_id")} />],
            ["Goal", <MonoId key="g" id={str(action, "goal_id")} />],
            ["Incident", <MonoId key="i" id={incidentId} />],
            ["Signal", <MonoId key="s" id={str(action, "signal_id")} />],
            ["Workflow run", <MonoId key="w" id={str(action, "workflow_run_id")} />],
            ["Correlation", <MonoId key="c" id={str(action, "correlation_id")} />],
            ["Root trigger", <MonoId key="r" id={str(action, "root_trigger_id")} />],
            ["Idempotency key", <MonoId key="k" id={str(action, "idempotency_key")} />],
            ["Actor", str(action, "actor") ?? "—"],
            ["Model version", str(action, "model_version") ?? "—"],
            ["Started", formatDateTime(str(action, "started_at"))],
            ["Completed", formatDateTime(str(action, "completed_at"))],
            ["Latency", `${formatInt(num(action, "latency_ms"))} ms`],
            ["Error code", str(action, "error_code") ?? "—"],
            [
              "Resource version",
              num(action, "resource_version") === null
                ? "—"
                : `v${num(action, "resource_version")}`,
            ],
          ]}
        />

        <div className="mt-4">
          <SectionLabel>Validated parameters</SectionLabel>
          <p className="font-mono text-[12px] text-ink">{compactValue(action.parameters)}</p>
        </div>

        {rows.length > 0 && (
          <div className="mt-4">
            <SectionLabel>Before / after state</SectionLabel>
            <div className="overflow-x-auto">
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
                      <td
                        className={`${TD} font-mono text-[11px] ${
                          row.changed
                            ? "text-[#8a3b2e] line-through decoration-[#8a3b2e]/40"
                            : "text-moss"
                        }`}
                      >
                        {row.before}
                      </td>
                      <td
                        className={`${TD} font-mono text-[11px] ${
                          row.changed ? "font-medium text-moss" : "text-moss"
                        }`}
                      >
                        {row.after}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {expectedEffect && Object.keys(expectedEffect).length > 0 && (
          <div className="mt-4">
            <SectionLabel>Expected commercial effect</SectionLabel>
            <RecordGrid record={expectedEffect} columns={3} />
          </div>
        )}

        {constraintEvaluation && Object.keys(constraintEvaluation).length > 0 && (
          <div className="mt-4">
            <SectionLabel>Constraint evaluation</SectionLabel>
            <RecordGrid record={constraintEvaluation} columns={3} />
          </div>
        )}

        {strList(action, "generated_event_ids").length > 0 && (
          <div className="mt-4">
            <SectionLabel>Generated events</SectionLabel>
            <ul className="flex flex-col gap-1">
              {strList(action, "generated_event_ids").map((eventId) => (
                <li key={eventId} className="font-mono text-[11px] text-ink">
                  {eventId}
                </li>
              ))}
            </ul>
          </div>
        )}

        <JsonDetails label="rollback payload" value={action.rollback_payload ?? {}} />
        <JsonDetails label="full ledger record" value={data} />
      </Panel>
    </div>
  );
}
