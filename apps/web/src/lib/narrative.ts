import type { GoalRelevance, MerchantDecisionStatus } from "./types";

export function goalRelationLabel(relevance: GoalRelevance): string {
  return relevance.explanation;
}

/**
 * Statuses that are no longer live work: the story either closed or ended in a
 * terminal state only the merchant can move forward. Everything else counts as
 * "in flight" wherever the UI talks about what Margvia is actively handling.
 */
export const SETTLED_STATUSES: ReadonlySet<MerchantDecisionStatus> = new Set([
  "Resolved",
  "Change reversed",
  "Blocked — needs your review",
  "Reviewed — no action worth taking",
  "Closed by you",
  "Waiting on your review",
  "Attempt failed — needs you",
  "Waiting on your review",
]);

export function isStoryInFlight(status: MerchantDecisionStatus): boolean {
  return !SETTLED_STATUSES.has(status);
}

/**
 * Terminal outcomes only the merchant can move forward (blocked / failed).
 *
 * A deliberate no-action is settled but deliberately NOT here: the agent
 * evaluated permitted options and judged none worth taking, so nothing is
 * stuck and nothing is the merchant's to unblock. It stays readable in the
 * decisions workspace for anyone who wants to disagree with the judgement —
 * listing it under "Waiting on your review" would repeat, in a new costume,
 * the very mislabeling this status exists to end.
 */
export const NEEDS_REVIEW_STATUSES: ReadonlySet<MerchantDecisionStatus> = new Set([
  "Blocked — needs your review",
  "Attempt failed — needs you",
]);

export function storyNeedsReview(status: MerchantDecisionStatus): boolean {
  return NEEDS_REVIEW_STATUSES.has(status);
}

export function merchantStatusTone(status: MerchantDecisionStatus): string {
  switch (status) {
    case "Taking action":
    case "Measuring results":
      return "border-brass/50 bg-brass/10 text-brass";
    case "Resolved":
    case "Closed by you":
      return "border-moss/50 bg-moss/10 text-moss";
    case "Change reversed":
    case "Blocked — needs your review":
    case "Waiting on your review":
    case "Attempt failed — needs you":
      return "border-[#8a3b2e]/50 bg-[#8a3b2e]/10 text-[#8a3b2e]";
    // Explicit, not a fallthrough: a considered no-action is neither good news
    // nor an alarm, so it reads neutral rather than borrowing either color.
    case "Reviewed — no action worth taking":
      return "border-line bg-linen text-moss";
    case "Adjusting strategy":
      return "border-amber-700/50 bg-amber-500/10 text-amber-800";
    default:
      return "border-line bg-linen text-moss";
  }
}
