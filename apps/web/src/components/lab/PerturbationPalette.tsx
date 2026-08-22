"use client";

/**
 * Sandbox palette (PRD 23): merchant-facing perturbations on a live run.
 *
 * Each card injects one server-side recipe — ordinary raw commerce events fed
 * through the normal ingestion path — and Margvia is left to notice, decide
 * and act on its own. The palette only works while the business clock is
 * moving (run status `running` or `extended`); everything else is a read.
 */

import { useState } from "react";

import { api, useSandboxPerturbations } from "@/lib/api";
import { errorMessage } from "@/lib/lab";
import type {
  PerturbationInjection,
  PerturbationIntensity,
  PerturbationRecipe,
  ScenarioRun,
} from "@/lib/types";

import { ErrorNote, LabButton } from "./ui";

const NOT_LIVE_LINE = "Run the scenario — or continue the week — to poke the business.";

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = [
  "Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

/** "Tue 26 Aug 03:40" in UTC (business time spans simulated days). */
function businessStamp(iso: string): string | null {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  const hours = String(date.getUTCHours()).padStart(2, "0");
  const minutes = String(date.getUTCMinutes()).padStart(2, "0");
  return `${WEEKDAYS[date.getUTCDay()]} ${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${hours}:${minutes}`;
}

function confirmationLine(result: PerturbationInjection): string {
  const stamp = result.business_time ? businessStamp(result.business_time) : null;
  const summary = result.summary.replace(/ — watch the feed\.$/, "");
  return stamp
    ? `${summary} at ${stamp} business time — watch the feed.`
    : result.summary;
}

function RecipeCard({
  recipe,
  disabled,
  onInjected,
}: {
  recipe: PerturbationRecipe;
  disabled: boolean;
  onInjected: () => void;
}) {
  const [targetId, setTargetId] = useState<string>(recipe.targets[0]?.target_id ?? "");
  const [intensity, setIntensity] = useState<PerturbationIntensity>("medium");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<string | null>(null);

  const needsTarget = recipe.target_kind !== null;
  const selectedTarget = recipe.targets.find((target) => target.target_id === targetId);
  const intensityLabel = recipe.intensities.find(
    (option) => option.intensity === intensity,
  )?.label;

  async function inject() {
    setPending(true);
    setError(null);
    setConfirmation(null);
    try {
      const result = await api.injectPerturbation(recipe.recipe_id, {
        intensity,
        ...(needsTarget && targetId ? { target_id: targetId } : {}),
      });
      setConfirmation(confirmationLine(result));
      onInjected();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setPending(false);
    }
  }

  return (
    <article className="flex flex-col gap-2.5 rounded-md border border-line bg-paper p-3.5">
      <header>
        <h3 className="font-display text-base font-medium text-ink">{recipe.title}</h3>
        <p className="mt-1 text-[12px] leading-relaxed text-ink/80">{recipe.description}</p>
        <p className="mt-1 text-[11px] leading-relaxed text-moss">{recipe.reaction}</p>
      </header>

      {needsTarget && (
        <label className="flex flex-col gap-1">
          <span className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
            {recipe.target_kind === "campaign" ? "Campaign" : "Product"}
          </span>
          <select
            value={targetId}
            onChange={(event) => setTargetId(event.target.value)}
            disabled={disabled || pending}
            className="rounded-sm border border-line bg-paper px-2 py-1.5 font-mono text-[11px] text-ink disabled:cursor-not-allowed disabled:opacity-40"
          >
            {recipe.targets.length === 0 && <option value="">Nothing available</option>}
            {recipe.targets.map((target) => (
              <option key={target.target_id} value={target.target_id}>
                {target.label} — {target.detail}
              </option>
            ))}
          </select>
        </label>
      )}

      <div className="flex flex-col gap-1">
        <span className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
          How hard
        </span>
        <div className="flex gap-1.5" role="group" aria-label={`${recipe.title} intensity`}>
          {recipe.intensities.map((option) => (
            <button
              key={option.intensity}
              type="button"
              disabled={disabled || pending}
              aria-pressed={intensity === option.intensity}
              onClick={() => setIntensity(option.intensity)}
              className={`rounded-sm border px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.16em] transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
                intensity === option.intensity
                  ? "border-ink bg-ink text-paper"
                  : "border-line bg-paper text-ink hover:border-moss hover:text-moss"
              }`}
            >
              {option.intensity}
            </button>
          ))}
        </div>
        {intensityLabel && <p className="text-[11px] text-moss">{intensityLabel}</p>}
      </div>

      <div className="mt-auto flex items-center gap-2 pt-1">
        <LabButton
          label={`Unleash on the ${recipe.target_kind === "campaign" ? "campaign" : "store"}`}
          primary
          busy={pending}
          disabled={disabled || (needsTarget && !selectedTarget)}
          onClick={() => void inject()}
        />
      </div>

      {confirmation && (
        <p
          role="status"
          className="rounded-sm border border-moss/40 bg-moss/10 px-2.5 py-1.5 text-[11px] leading-relaxed text-moss"
        >
          {confirmation}
        </p>
      )}
      {error && <ErrorNote message={error} />}
    </article>
  );
}

export default function PerturbationPalette({
  runStatus,
  onInjected,
}: {
  runStatus: ScenarioRun["status"];
  /** Called after any successful injection so the page can refresh its reads. */
  onInjected?: () => void;
}) {
  const { data: catalog, mutate } = useSandboxPerturbations();
  const live = runStatus === "running" || runStatus === "extended";

  return (
    <section className="rounded-md border border-line bg-paper p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <div>
          <h2 className="font-display text-lg font-medium text-ink">Poke the business</h2>
          <p className="mt-1 text-[12px] text-moss">
            Throw a problem at the store and watch Margvia notice, decide and act on its own.
          </p>
        </div>
        {!live && (
          <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss/80">
            {NOT_LIVE_LINE}
          </p>
        )}
      </div>

      {live && catalog && !catalog.goal_active && (
        <p className="mt-3 rounded-sm border border-amber-600/40 bg-amber-500/10 px-2.5 py-1.5 text-[11px] leading-relaxed text-amber-700">
          {catalog.goal_hint} Activate a goal so Margvia can act on what it finds.
        </p>
      )}

      {catalog ? (
        <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {catalog.recipes.map((recipe) => (
            <RecipeCard
              key={recipe.recipe_id}
              recipe={recipe}
              disabled={!live}
              onInjected={() => {
                void mutate();
                onInjected?.();
              }}
            />
          ))}
        </div>
      ) : (
        <p className="mt-3 rounded-md border border-line bg-linen/60 px-4 py-6 text-center text-[12px] text-moss">
          Preparing the palette…
        </p>
      )}
    </section>
  );
}
