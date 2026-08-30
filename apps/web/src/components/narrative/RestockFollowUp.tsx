import { formatBusinessStamp } from "@/lib/console";
import type { MerchantFollowUp } from "@/lib/types";

const ETA_DATE = new Intl.DateTimeFormat("en-GB", {
  weekday: "short",
  day: "2-digit",
  month: "short",
  timeZone: "UTC",
});

/**
 * `request_restock` persists the inbound lot's ETA as a date ("2026-09-02"),
 * so the card shows a date — stamping it "00:00 UTC" would invent a time the
 * supplier never promised. A full timestamp (future-proof) keeps the business stamp.
 */
export function formatRestockEta(eta: string | null): string | null {
  if (!eta) return null;
  if (eta.includes("T")) return formatBusinessStamp(eta);
  const date = new Date(`${eta}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return null;
  return ETA_DATE.format(date);
}

/**
 * The one thing Margvia cannot do on its own: a `request_restock` only becomes
 * real once the owner places the order with the supplier. This card is the
 * hand-off — every number comes from the persisted follow-up, and a missing
 * lead time or ETA simply leaves the fragment out rather than guessing.
 */
export default function RestockFollowUp({ followUp }: { followUp: MerchantFollowUp }) {
  const eta = formatRestockEta(followUp.eta);
  const leadTime =
    followUp.lead_time_days !== null ? `, ${followUp.lead_time_days}-day lead time` : "";
  const expected = eta ? `, expected ${eta}` : "";
  return (
    <aside className="mt-3 border border-line bg-linen px-4 py-3">
      <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-brass">Your call</p>
      <h3 className="mt-1 font-display text-lg font-medium leading-snug text-ink">
        Restock requested — {followUp.units} units of {followUp.product_name}
      </h3>
      <p className="mt-1 text-sm text-moss">
        Margvia asked for {followUp.units} units{leadTime}{expected}.
      </p>
      <p className="mt-2 text-sm leading-relaxed text-ink">
        Place the order with your supplier to make it real. Margvia is already counting these
        units in its forecast.
      </p>
    </aside>
  );
}
