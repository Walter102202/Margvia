import { formatDateTime, formatPct, formatUsd } from "@/lib/console";
import type { ContractFormState } from "@/lib/console";
import type { GoalContract, ToolName } from "@/lib/types";

const ACTION_LABELS: Record<ToolName, string> = {
  update_product_price: "Adjust product prices",
  update_product_discount: "Adjust product discounts",
  create_bundle: "Create product bundles",
  pause_bundle: "Pause a product bundle",
  replace_bundle_product: "Replace a product inside a bundle",
  reorder_storefront: "Reorder products on the storefront",
  set_featured_product: "Choose the featured product",
  create_campaign: "Create a marketing campaign",
  pause_campaign: "Pause a marketing campaign",
  update_free_shipping_threshold: "Change the free-shipping threshold",
  update_checkout_message: "Change the checkout message",
  request_restock: "Request an inventory restock",
  update_product_status: "Take a product off sale, or put it back",
  rollback_action: "Reverse a previous change",
};

type GoalReview = {
  sourceText: string;
  metric: string;
  direction: string;
  targetValue: number | string | null;
  comparisonBaseline: string;
  startAt: string;
  endAt: string;
  timezone: string;
  minimumGrossMargin: number | string;
  maximumMarketingSpend: number | string;
  maximumPriceChange: number | string;
  maximumDiscount: number | string;
  maximumStockoutRisk: number | string;
  maximumExpectedDownside: number | string;
  minimumPlanConfidence: number | string;
  allowedActions: ToolName[];
};

function asNumber(value: number | string): number | null {
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function reviewFromGoal(goal: GoalContract | ContractFormState): GoalReview {
  if ("objective" in goal) {
    return {
      sourceText: goal.source_text,
      metric: goal.objective.metric,
      direction: goal.objective.direction,
      targetValue: goal.objective.target_value,
      comparisonBaseline: goal.objective.comparison_baseline,
      startAt: goal.horizon.start_at,
      endAt: goal.horizon.end_at,
      timezone: goal.horizon.timezone,
      minimumGrossMargin: goal.hard_constraints.minimum_gross_margin_pct,
      maximumMarketingSpend: goal.hard_constraints.maximum_marketing_spend,
      maximumPriceChange: goal.risk_constraints.maximum_price_change_pct_per_action,
      maximumDiscount: goal.risk_constraints.maximum_discount_pct,
      maximumStockoutRisk:
        goal.risk_constraints.maximum_stockout_probability_after_action,
      maximumExpectedDownside: goal.risk_constraints.maximum_expected_downside,
      minimumPlanConfidence: goal.risk_constraints.minimum_plan_confidence,
      allowedActions: goal.allowed_actions,
    };
  }
  return {
    sourceText: goal.source_text,
    metric: goal.metric,
    direction: goal.direction,
    targetValue: goal.target_value,
    comparisonBaseline: goal.comparison_baseline,
    startAt: goal.start_at,
    endAt: goal.end_at,
    timezone: goal.timezone,
    minimumGrossMargin: goal.minimum_gross_margin_pct,
    maximumMarketingSpend: goal.maximum_marketing_spend,
    maximumPriceChange: goal.maximum_price_change_pct_per_action,
    maximumDiscount: goal.maximum_discount_pct,
    maximumStockoutRisk: goal.maximum_stockout_probability_after_action,
    maximumExpectedDownside: goal.maximum_expected_downside,
    minimumPlanConfidence: goal.minimum_plan_confidence,
    allowedActions: goal.allowed_actions,
  };
}

function objectiveSentence(review: GoalReview): string {
  const metric =
    review.metric === "net_revenue" ? "net revenue" : review.metric.replaceAll("_", " ");
  const verb = review.direction === "maximize" ? "Increase" : "Improve";
  const baseline =
    review.comparisonBaseline === "forecast_no_action"
      ? "the forecast if no changes are made"
      : review.comparisonBaseline.replaceAll("_", " ");
  const target =
    review.targetValue === null || review.targetValue === ""
      ? ""
      : ` to ${review.targetValue}`;
  return `${verb} ${metric}${target}, compared with ${baseline}.`;
}

function percentageBoundary(
  prefix: string,
  value: number | string,
  suffix = "",
): string | null {
  const parsed = asNumber(value);
  return parsed === null ? null : `${prefix}${formatPct(parsed)}${suffix}`;
}

export default function GoalBoundaries({ goal }: { goal: GoalContract | ContractFormState }) {
  const review = reviewFromGoal(goal);
  const margin = percentageBoundary(
    "Keep gross margin at or above ",
    review.minimumGrossMargin,
    ".",
  );
  const price = percentageBoundary(
    "Limit each product price change to ",
    review.maximumPriceChange,
    ".",
  );
  const discount = percentageBoundary(
    "Keep discounts at or below ",
    review.maximumDiscount,
    ".",
  );
  const stockout = percentageBoundary(
    "Keep post-change stockout risk at or below ",
    review.maximumStockoutRisk,
    ".",
  );
  const confidence = percentageBoundary(
    "Use plans only when confidence is at least ",
    review.minimumPlanConfidence,
    ".",
  );
  const budget = asNumber(review.maximumMarketingSpend);
  const downside = asNumber(review.maximumExpectedDownside);
  const boundaries = [
    margin,
    budget === null ? null : `Spend no more than ${formatUsd(budget)} on marketing.`,
    price,
    discount,
    stockout,
    downside === null ? null : `Limit expected downside to ${formatUsd(downside)}.`,
    confidence,
  ].filter((item): item is string => Boolean(item));

  return (
    <div className="grid gap-5 lg:grid-cols-[1fr_1.2fr]">
      <div>
        <h3 className="font-display text-base font-medium text-ink">What Margvia understood</h3>
        <p className="mt-2 text-[15px] leading-relaxed text-ink">
          {objectiveSentence(review)}
        </p>
        {review.sourceText && (
          <p className="mt-2 border-l-2 border-brass pl-3 text-sm italic leading-relaxed text-moss">
            “{review.sourceText}”
          </p>
        )}
        <p className="mt-3 text-[12px] text-moss">
          Work from {formatDateTime(review.startAt)} through {formatDateTime(review.endAt)} ({review.timezone}).
        </p>
      </div>

      <div className="grid gap-5 sm:grid-cols-2">
        <div>
          <h3 className="font-display text-base font-medium text-ink">
            Boundaries Margvia must respect
          </h3>
          <ul className="mt-2 flex flex-col gap-1.5 text-sm leading-relaxed text-ink">
            {boundaries.map((boundary) => (
              <li key={boundary} className="flex gap-2">
                <span className="text-brass" aria-hidden="true">•</span>
                <span>{boundary}</span>
              </li>
            ))}
          </ul>
        </div>

        <div>
          <h3 className="font-display text-base font-medium text-ink">
            What Margvia may change
          </h3>
          <ul className="mt-2 flex flex-col gap-1.5 text-sm leading-relaxed text-ink">
            {review.allowedActions.map((action) => (
              <li key={action} className="flex gap-2">
                <span className="text-moss" aria-hidden="true">✓</span>
                <span>{ACTION_LABELS[action]}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
