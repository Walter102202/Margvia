export type ScenarioCopyId =
  | "inventory_risk"
  | "conversion_drop"
  | "margin_risk"
  | "campaign_failure"
  | "bundle_opportunity"
  | "overstock"
  | "checkout_friction"
  | "weekly_autopilot";

export interface ScenarioBusinessCopy {
  situation: string;
  whyItMatters: string;
  whatToWatch: string;
  successLooksLike: string;
  durationLabel: string;
}

export const SCENARIO_COPY: Record<ScenarioCopyId, ScenarioBusinessCopy> = {
  inventory_risk: {
    situation:
      "A demand spike and a damaged shipment sharply reduce Hair Oil availability.",
    whyItMatters:
      "The product may sell out before the goal ends, putting revenue and customer availability at risk.",
    whatToWatch:
      "Watch the stockout risk, the option Margvia selects, the exact change and the follow-up result.",
    successLooksLike:
      "Stockout risk falls below the goal limit while gross margin remains protected.",
    durationLabel: "About one minute",
  },
  conversion_drop: {
    situation:
      "A burst of low-intent referral traffic brings more visitors who are not buying.",
    whyItMatters:
      "Lower conversion puts the weekly revenue outcome at risk even though traffic is increasing.",
    whatToWatch:
      "Watch which storefront change Margvia chooses and whether conversion begins recovering.",
    successLooksLike:
      "Conversion moves back toward its recent baseline without breaching margin or availability limits.",
    durationLabel: "About one minute",
  },
  margin_risk: {
    situation:
      "Supplier costs increase while an older promotion keeps several selling prices low.",
    whyItMatters:
      "Projected gross margin may fall below the minimum promised in the active goal.",
    whatToWatch:
      "Watch how Margvia protects margin, which products change and whether revenue remains healthy.",
    successLooksLike:
      "Projected margin returns above the goal floor with a bounded effect on demand.",
    durationLabel: "About one minute",
  },
  campaign_failure: {
    situation:
      "The active VIP campaign keeps spending while the revenue it generates stalls.",
    whyItMatters:
      "The campaign is losing money and consuming budget that could support the revenue goal elsewhere.",
    whatToWatch:
      "Watch whether Margvia pauses the campaign, the budget protected and the next review.",
    successLooksLike:
      "Unprofitable spend stops while total marketing remains within the goal budget.",
    durationLabel: "About one minute",
  },
  bundle_opportunity: {
    situation:
      "Customers begin buying shampoo and conditioner together much more often.",
    whyItMatters:
      "A well-priced bundle could raise order value and revenue without creating an inventory problem.",
    whatToWatch:
      "Watch the bundle Margvia considers, its price, expected demand and protected margin.",
    successLooksLike:
      "The bundle creates incremental revenue while both products remain available and profitable.",
    durationLabel: "About one minute",
  },
  overstock: {
    situation:
      "A warehouse recount finds a large pallet of body butter that has been sitting for weeks.",
    whyItMatters:
      "Slow-moving inventory ties up capital and may remain unsold beyond the goal period.",
    whatToWatch:
      "Watch the sell-through action Margvia chooses and the margin boundary it preserves.",
    successLooksLike:
      "Expected days of supply fall while the action remains above the minimum margin.",
    durationLabel: "About one minute",
  },
  checkout_friction: {
    situation:
      "A carrier rate increase causes more shoppers to abandon checkout because of shipping cost.",
    whyItMatters:
      "Customers who intended to buy are leaving at the final step, creating avoidable lost revenue.",
    whatToWatch:
      "Watch the checkout change Margvia chooses and whether completion improves afterward.",
    successLooksLike:
      "Checkout completion recovers without overspending on shipping or reducing margin below the goal.",
    durationLabel: "About one minute",
  },
  weekly_autopilot: {
    situation:
      "A full business week combines demand changes, campaign performance, conversion pressure and a new sales opportunity.",
    whyItMatters:
      "This shows how Margvia keeps several decisions aligned with one goal as conditions change over time.",
    whatToWatch:
      "Watch daily decisions, verification, strategy adjustments and any change Margvia reverses.",
    successLooksLike:
      "The week ends with higher expected revenue while margin, marketing spend and availability remain within bounds.",
    durationLabel: "Several minutes across seven simulated days",
  },
};

export function scenarioBusinessCopy(scenarioId: string): ScenarioBusinessCopy {
  return (
    SCENARIO_COPY[scenarioId as ScenarioCopyId] ?? {
      situation: "Business conditions change enough to require a new decision.",
      whyItMatters: "The change may affect the active business goal.",
      whatToWatch: "Watch what Margvia decides, changes and verifies.",
      successLooksLike: "The business moves closer to its goal while respecting every boundary.",
      durationLabel: "A few minutes",
    }
  );
}
