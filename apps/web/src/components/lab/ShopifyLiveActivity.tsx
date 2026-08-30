import { businessName } from "@/lib/lab";
import type {
  ShopifyActivity,
  ShopifyActivityEvaluation,
  ShopifyActivityItem,
} from "@/lib/types";

function decisionLabel(decision: string): string {
  const labels: Record<string, string> = {
    TRIGGERED: "Triggered",
    UPDATED_EXISTING_INCIDENT: "Updated existing situation",
    SUPPRESSED: "Suppressed",
    NO_MATERIAL_CHANGE: "No material change",
  };
  return labels[decision] ?? businessName(decision, {});
}

function detectorLabel(name: string): string {
  const title = businessName(name, {});
  return title ? `${title.charAt(0)}${title.slice(1).toLowerCase()}` : "Detector evaluation";
}

function eventLine(item: ShopifyActivityItem): string {
  const lines = Array.isArray(item.payload.items) ? item.payload.items : [];
  const first = lines[0];
  if (first && typeof first === "object") {
    const sku = String((first as Record<string, unknown>).sku ?? "");
    const quantity = Number((first as Record<string, unknown>).quantity ?? 0);
    if (sku && Number.isFinite(quantity) && quantity > 0) return `${sku} × ${quantity}`;
  }
  const entity = item.entity_ids.at(-1);
  return entity ? businessName(entity, {}) : businessName(item.event_type, {});
}

function Evaluation({ evaluation }: { evaluation: ShopifyActivityEvaluation }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 py-2 text-xs">
      <span className="text-ink">{detectorLabel(evaluation.detector_name)}</span>
      <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-moss">
        {decisionLabel(evaluation.decision)}
      </span>
    </li>
  );
}

export default function ShopifyLiveActivity({ activity }: { activity: ShopifyActivity }) {
  if (!activity.enabled) return null;

  return (
    <section className="mt-6 rounded-md border border-moss/40 bg-moss/5 p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
            Live from Shopify
          </p>
          <h2 className="mt-1 font-display text-xl font-medium text-ink">
            Live Shopify activity
          </h2>
          <p className="mt-1 text-sm text-moss">
            Every store event is evaluated, even when no action is needed.
          </p>
        </div>
        {activity.shop_domain && (
          <span className="font-mono text-[10px] text-moss">{activity.shop_domain}</span>
        )}
      </div>

      {activity.items.length === 0 ? (
        <p className="mt-4 rounded-sm border border-dashed border-line px-4 py-5 text-sm text-moss">
          Waiting for the next paid order or inventory change from Shopify…
        </p>
      ) : (
        <div className="mt-4 grid gap-3 lg:grid-cols-2">
          {activity.items.map((item) => (
            <article key={item.event_id} className="rounded-sm border border-line bg-paper px-4 py-3">
              <div className="flex items-center justify-between gap-3">
                <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-brass">
                  {item.topic || businessName(item.event_type, {})}
                </span>
                <time className="font-mono text-[10px] text-moss" dateTime={item.occurred_at}>
                  {new Date(item.occurred_at).toLocaleTimeString("en-US", {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </time>
              </div>
              <p className="mt-2 text-sm font-medium text-ink">{eventLine(item)}</p>
              {item.detector_evaluations.length > 0 ? (
                <ul className="mt-3">
                  {item.detector_evaluations.map((evaluation) => (
                    <Evaluation
                      key={`${item.event_id}:${evaluation.detector_name}`}
                      evaluation={evaluation}
                    />
                  ))}
                </ul>
              ) : (
                <p className="mt-3 border-t border-line/70 pt-2 text-xs text-moss">
                  Waiting for detector evaluations…
                </p>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
