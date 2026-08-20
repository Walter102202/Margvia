"use client";

/**
 * Manual rollback control (PRD 22.4): POST /v1/actions/{id}/rollback with a
 * two-step confirmation. The API records the intervention on the incident and
 * restores the captured before-state through the ToolGateway.
 */

import { useState } from "react";

import { ApiError, api } from "@/lib/api";
import type { ToolCallResult } from "@/lib/types";
import { errorLines } from "@/lib/console";

const BASE =
  "rounded-sm border px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.14em] transition-colors disabled:cursor-not-allowed disabled:opacity-50";

export default function RollbackButton({
  actionId,
  disabled = false,
  onDone,
}: {
  actionId: string;
  /** Disable when the action has nothing to roll back (failed/skipped). */
  disabled?: boolean;
  onDone?: (result: ToolCallResult) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ToolCallResult | null>(null);
  const [errors, setErrors] = useState<string[]>([]);

  const rollback = async () => {
    setBusy(true);
    setErrors([]);
    try {
      const response = await api.rollbackAction(actionId);
      setResult(response);
      setConfirming(false);
      onDone?.(response);
    } catch (error) {
      setErrors(
        error instanceof ApiError
          ? errorLines(error.detail)
          : [error instanceof Error ? error.message : String(error)],
      );
    } finally {
      setBusy(false);
    }
  };

  if (result) {
    return (
      <span
        className={`font-mono text-[10px] uppercase tracking-[0.14em] ${
          result.status === "SUCCESS" ? "text-moss" : "text-[#8a3b2e]"
        }`}
      >
        rollback {result.status}
        {result.error_code ? ` (${result.error_code})` : ""}
      </span>
    );
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {!confirming ? (
        <button
          type="button"
          className={`${BASE} border-[#8a3b2e]/60 bg-paper text-[#8a3b2e] hover:bg-[#8a3b2e]/10`}
          onClick={() => setConfirming(true)}
          disabled={disabled || busy}
          title={disabled ? "Nothing to roll back for this action" : "Restore the captured before-state"}
        >
          Roll back…
        </button>
      ) : (
        <>
          <button
            type="button"
            className={`${BASE} border-[#8a3b2e] bg-[#8a3b2e] text-paper hover:opacity-90`}
            onClick={rollback}
            disabled={busy}
          >
            {busy ? "Rolling back…" : "Confirm rollback"}
          </button>
          <button
            type="button"
            className={`${BASE} border-line bg-paper text-ink hover:border-moss`}
            onClick={() => setConfirming(false)}
            disabled={busy}
          >
            Keep
          </button>
        </>
      )}
      {errors.map((line) => (
        <span key={line} className="text-[11px] text-[#8a3b2e]">
          {line}
        </span>
      ))}
    </span>
  );
}
