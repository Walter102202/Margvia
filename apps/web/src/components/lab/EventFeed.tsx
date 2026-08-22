"use client";

/**
 * Live feed of the raw operational events injected by the scenario run
 * (PRD 23 core rule: raw events only). Newest first; new rows slide in with
 * GSAP; every row expands into the full persisted RawEvent envelope.
 *
 * Payload availability note: the merchant API exposes raw event documents
 * through incident traces, so an injected event that has not (yet) fed a
 * detector evaluation linked to an incident shows its id and a hint instead
 * of the payload body.
 */

import { useMemo, useRef } from "react";

import type { RawEventDoc } from "@/lib/lab";
import { formatStamp } from "@/lib/lab";

import JsonViewer from "./JsonViewer";
import { Chip, EmptyState } from "./ui";
import { useFeedSlideIn } from "./useFeedSlideIn";

export default function EventFeed({
  injectedIds,
  eventsById,
}: {
  /** Chronological (append-order) event ids from the scenario run doc. */
  injectedIds: string[];
  eventsById: Record<string, RawEventDoc>;
}) {
  const listRef = useRef<HTMLOListElement>(null);
  const newestFirst = useMemo(() => [...injectedIds].reverse(), [injectedIds]);
  useFeedSlideIn(listRef, newestFirst.join("|"));

  const pendingCount = injectedIds.filter((id) => !eventsById[id]).length;

  if (injectedIds.length === 0) {
    return <EmptyState>no events injected yet — run or step the scenario</EmptyState>;
  }

  return (
    <>
      {pendingCount > 0 && (
        <p className="border-b border-line px-3 py-1.5 font-mono text-[10px] text-moss/70">
          {pendingCount} payload{pendingCount === 1 ? "" : "s"} not yet visible — raw events
          surface through incident traces once a detector evaluation references them
        </p>
      )}
      <ol ref={listRef} className="divide-y divide-line">
      {newestFirst.map((eventId, index) => {
        const doc = eventsById[eventId];
        const sequence = injectedIds.length - index;
        return (
          <li key={eventId} data-feed-key={eventId} className="px-3 py-2">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <span className="w-8 shrink-0 font-mono text-[10px] text-moss/70">
                #{sequence}
              </span>
              <span className="font-mono text-[11px] text-ink">
                {doc ? formatStamp(doc.occurred_at) : "—"}
              </span>
              <Chip tone={doc ? "ink" : "neutral"}>{doc?.event_type ?? "event"}</Chip>
              <span className="font-mono text-[11px] text-moss" title={eventId}>
                {eventId}
              </span>
              {doc && doc.entity_ids.length > 0 && (
                <span className="font-mono text-[10px] text-moss/70">
                  {doc.entity_ids.join(" · ")}
                </span>
              )}
              {doc && <span className="font-mono text-[10px] text-moss/70">src {doc.source}</span>}
            </div>
            {doc && (
              <div className="mt-1 pl-11">
                <JsonViewer value={doc} label="raw event payload" />
              </div>
            )}
          </li>
        );
      })}
      </ol>
    </>
  );
}
