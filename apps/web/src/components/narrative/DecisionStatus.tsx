import { merchantStatusTone } from "@/lib/narrative";
import type { MerchantDecisionStatus } from "@/lib/types";

export default function DecisionStatus({ status }: { status: MerchantDecisionStatus }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-1 font-mono text-[10px] uppercase tracking-[0.12em] ${merchantStatusTone(status)}`}
    >
      <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />
      {status}
    </span>
  );
}
