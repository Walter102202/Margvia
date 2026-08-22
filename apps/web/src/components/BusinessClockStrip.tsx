"use client";

/**
 * The business clock: one strip showing the virtual "now" every console and
 * lab surface lives on (margvia_domain.business_clock via /v1/dashboard and
 * the scenario-run reads). While the Scenario Lab compresses a week into
 * minutes, this is where the merchant SEES time run — and where they can
 * pause it, continue it past the completed week (the `extended` state), or
 * end the simulation and return to today.
 */

import Link from "next/link";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { errorMessage } from "@/lib/lab";
import type { BusinessClock } from "@/lib/types";

const BUTTON =
  "rounded-sm border px-3 py-1.5 font-mono text-[11px] uppercase tracking-[0.14em] transition-colors disabled:cursor-not-allowed disabled:opacity-50";
const PRIMARY_BUTTON = `${BUTTON} border-ink bg-ink text-paper hover:bg-moss hover:border-moss`;
const SECONDARY_BUTTON = `${BUTTON} border-line bg-paper text-ink hover:border-moss hover:text-moss`;
const DANGER_BUTTON = `${BUTTON} border-[#8a3b2e]/60 bg-paper text-[#8a3b2e] hover:bg-[#8a3b2e]/10`;

const TICK_MS = 500;
const MAX_EXTRAPOLATION_MS = 2500;

const DATE_FORMAT = new Intl.DateTimeFormat("en-GB", {
  weekday: "short",
  day: "2-digit",
  month: "short",
  timeZone: "UTC",
});
const TIME_FORMAT = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "UTC",
});

type PendingAction = "pause" | "play" | "end" | null;

function dayLine(clock: BusinessClock): string {
  const { mode, day, total_days: totalDays } = clock;
  if (mode === "ready") return "The simulated week starts when the scenario runs.";
  if (day === null) return "";
  if (mode === "extended") return `Day ${day} — the week is over, time keeps running.`;
  if (mode === "completed") {
    return `Day ${day}${totalDays ? ` of ${totalDays}` : ""} — simulated week complete.`;
  }
  return `Day ${day}${totalDays ? ` of ${totalDays}` : ""}`;
}

/**
 * The displayed instant. Keyed by the parent on scenario_run_id + ticking, so
 * a new run — or the mode leaving running/extended — remounts it and resets
 * both the interpolation and the monotonic floor without any state juggling.
 */
function TickingTime({ clock, ticking }: { clock: BusinessClock; ticking: boolean }) {
  const baseNowIso = clock.now;
  const untilIso = clock.until;
  const speed = clock.speed ?? 1;

  // Interpolate the display between the 2s polls: the server instant plus the
  // real milliseconds since we received it, scaled by the simulation speed.
  // Wall-clock reads live inside the interval callback so render stays pure;
  // `forBase` guards against a stale interpolation from an earlier poll or run.
  const [interpolated, setInterpolated] = useState<{
    forBase: string;
    value: number;
  } | null>(null);
  // Monotonic display floor: the highest instant this ticking session has
  // shown. A fresh poll can re-anchor BELOW it (the server clock trails our
  // extrapolation), and the clock must hold still rather than run backwards.
  const [floor, setFloor] = useState<number | null>(null);

  useEffect(() => {
    if (!ticking || !baseNowIso) return;
    const base = new Date(baseNowIso).getTime();
    if (!Number.isFinite(base)) return;
    const untilMs = untilIso ? new Date(untilIso).getTime() : Number.NaN;
    const receivedAt = Date.now();
    const id = setInterval(() => {
      // Extrapolate only slightly past the poll interval, and never past the
      // server's `until` cap: while the engine processes a timeline entry its
      // clock is pinned there, and ticking further would overshoot and then
      // jump backwards on the next poll. Holding at the cap is intended.
      const elapsed = Math.min(Date.now() - receivedAt, MAX_EXTRAPOLATION_MS);
      const raw = base + elapsed * speed;
      const value = Number.isFinite(untilMs) ? Math.min(raw, untilMs) : raw;
      setInterpolated({ forBase: baseNowIso, value });
      setFloor((prev) => (prev === null || value > prev ? value : prev));
    }, TICK_MS);
    return () => clearInterval(id);
  }, [ticking, baseNowIso, speed, untilIso]);

  const baseMs = new Date(baseNowIso).getTime();
  let shownMs =
    ticking && interpolated !== null && interpolated.forBase === baseNowIso
      ? Math.max(interpolated.value, baseMs)
      : baseMs;
  if (ticking && floor !== null && floor > shownMs) shownMs = floor;
  const shownDate = Number.isFinite(shownMs) ? new Date(shownMs) : null;

  return (
    <>
      {shownDate
        ? `${DATE_FORMAT.format(shownDate)} · ${TIME_FORMAT.format(shownDate)}`
        : "—"}
      <span className="ml-1 text-sm font-normal text-moss">UTC</span>
    </>
  );
}

export default function BusinessClockStrip({
  clock,
  onChanged,
}: {
  clock: BusinessClock | null | undefined;
  onChanged?: () => void;
}) {
  const mode = clock?.mode ?? "real";
  const ticking = mode === "running" || mode === "extended";

  const [pending, setPending] = useState<PendingAction>(null);
  const [confirmingEnd, setConfirmingEnd] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!clock || mode === "real") return null;
  const scenarioId = clock.scenario_id;

  const invoke = async (action: PendingAction, call: () => Promise<unknown>) => {
    if (!scenarioId) return;
    setPending(action);
    setError(null);
    try {
      await call();
      setConfirmingEnd(false);
      onChanged?.();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setPending(null);
    }
  };

  return (
    <section
      aria-label="Business time"
      className="rounded-md border border-line bg-paper px-5 py-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
            Business time
            {ticking && (
              <span className="ml-2 inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-brass align-middle" />
            )}
          </p>
          <p className="mt-1 font-display text-2xl font-medium tabular-nums text-ink">
            <TickingTime
              key={`${clock.scenario_run_id ?? "none"}:${ticking ? "ticking" : "still"}`}
              clock={clock}
              ticking={ticking}
            />
          </p>
          <p className="mt-1 text-[12px] text-moss">
            {dayLine(clock)}
            {mode !== "ready" && (
              <span className="ml-2 font-mono text-[10px] uppercase tracking-[0.14em]">
                {new Intl.NumberFormat("en-US").format(clock.speed)}× real time
              </span>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {ticking && (
            <button
              className={SECONDARY_BUTTON}
              disabled={pending !== null}
              onClick={() => void invoke("pause", () => api.pauseScenario(scenarioId ?? ""))}
            >
              Pause
            </button>
          )}
          {mode === "paused" && (
            <button
              className={PRIMARY_BUTTON}
              disabled={pending !== null}
              onClick={() => void invoke("play", () => api.runScenario(scenarioId ?? ""))}
            >
              Resume
            </button>
          )}
          {mode === "completed" && (
            <button
              className={PRIMARY_BUTTON}
              disabled={pending !== null}
              onClick={() =>
                void invoke("play", () => api.continueScenario(scenarioId ?? ""))
              }
            >
              Continue the week
            </button>
          )}
          {mode === "ready" ? (
            <Link
              href="/lab"
              className="font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink"
            >
              Open the Scenario Lab
            </Link>
          ) : (
            !confirmingEnd && (
              <button
                className={DANGER_BUTTON}
                disabled={pending !== null}
                onClick={() => setConfirmingEnd(true)}
              >
                End simulation
              </button>
            )
          )}
        </div>
      </div>

      {confirmingEnd && (
        <div
          role="alertdialog"
          aria-label="End the simulation?"
          className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-sm border border-[#8a3b2e]/40 bg-[#8a3b2e]/5 px-4 py-3"
        >
          <p className="text-sm text-ink">
            This ends the simulation: business data returns to today and everything
            the simulation produced is erased — including your active goal.
          </p>
          <div className="flex gap-2">
            <button
              className={DANGER_BUTTON}
              disabled={pending !== null}
              onClick={() => void invoke("end", () => api.resetScenario(scenarioId ?? ""))}
            >
              Yes, end simulation
            </button>
            <button
              className={SECONDARY_BUTTON}
              disabled={pending !== null}
              onClick={() => setConfirmingEnd(false)}
            >
              Keep it
            </button>
          </div>
        </div>
      )}

      {error && (
        <p role="alert" className="mt-3 text-[12px] text-[#8a3b2e]">
          {error}
        </p>
      )}
    </section>
  );
}
