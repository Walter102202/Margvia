import type { GoalRelevance, MerchantDecisionStatus } from "./types";

export function goalRelationLabel(relevance: GoalRelevance): string {
  return relevance.explanation;
}

export function merchantStatusTone(status: MerchantDecisionStatus): string {
  switch (status) {
    case "Taking action":
    case "Measuring results":
      return "border-brass/50 bg-brass/10 text-brass";
    case "Resolved":
      return "border-moss/50 bg-moss/10 text-moss";
    case "Change reversed":
      return "border-[#8a3b2e]/50 bg-[#8a3b2e]/10 text-[#8a3b2e]";
    case "Adjusting strategy":
      return "border-amber-700/50 bg-amber-500/10 text-amber-800";
    default:
      return "border-line bg-linen text-moss";
  }
}
