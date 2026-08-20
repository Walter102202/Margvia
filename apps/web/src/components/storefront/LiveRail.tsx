"use client";

/**
 * Live telemetry rail: state version + last sync, straight from the dashboard
 * snapshot. The one storefront element that says out loud what makes this shop
 * different — a live operator is merchandising it.
 */

import { useDashboard } from "@/lib/api";
import { formatTime } from "@/lib/storefront";

export default function LiveRail() {
  const { data } = useDashboard();

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-line py-3 font-mono text-[10px] uppercase tracking-[0.2em] text-moss">
      <span className="flex items-center gap-2 text-ink">
        <span className="live-dot" aria-hidden="true" />
        Merchandised live
      </span>
      {data && (
        <>
          <span key={data.state_version} className="value-tick">
            state v{data.state_version}
          </span>
          <span>synced {formatTime(data.as_of)}</span>
          {data.autonomy && <span>agent {data.autonomy.goal_status}</span>}
        </>
      )}
    </div>
  );
}
