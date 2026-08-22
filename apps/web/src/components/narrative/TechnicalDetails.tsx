import type { ReactNode } from "react";

import type { IncidentTrace } from "@/lib/types";

import { CloudTraceLink } from "../console/primitives";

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
          <Payload value={artifacts.verifications} />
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
