"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import type { OutboundNotification } from "@/lib/types";

const DISPLAY_MS = 5000;

export default function TelegramSentBubble({
  notifications,
  headlineByIncident,
}: {
  notifications: OutboundNotification[] | undefined;
  headlineByIncident: Record<string, string>;
}) {
  const initialized = useRef(false);
  const seen = useRef(new Set<string>());
  const [queue, setQueue] = useState<OutboundNotification[]>([]);
  const current = queue[0] ?? null;

  useEffect(() => {
    if (notifications === undefined) return;
    const chronological = [...notifications].sort((left, right) =>
      left.sent_at.localeCompare(right.sent_at),
    );
    if (!initialized.current) {
      for (const notification of chronological) seen.current.add(notification.delivery_id);
      initialized.current = true;
      return;
    }
    const unseen = chronological.filter(
      (notification) => !seen.current.has(notification.delivery_id),
    );
    if (unseen.length === 0) return;
    for (const notification of unseen) seen.current.add(notification.delivery_id);
    setQueue((pending) => [...pending, ...unseen]);
  }, [notifications]);

  useEffect(() => {
    if (!current) return;
    const timeout = window.setTimeout(
      () => setQueue((pending) => pending.slice(1)),
      DISPLAY_MS,
    );
    return () => window.clearTimeout(timeout);
  }, [current]);

  if (!current) return null;

  const headline = headlineByIncident[current.incident_id] ?? "this decision";
  const sent = current.channel === "telegram" && current.status === "SENT";
  const failed = current.channel === "telegram" && current.status === "FAILED";
  const label = sent ? "Telegram · Sent" : failed ? "Telegram · Failed" : "Telegram · Not connected";
  const message = sent
    ? `Message sent to Telegram about ${headline}.`
    : failed
      ? `Telegram could not send the message about ${headline}.`
      : `Telegram is not connected. Margvia kept the message about ${headline} in the decision thread.`;
  return (
    <aside
      key={current.delivery_id}
      role="status"
      aria-live="polite"
      className="telegram-sent-bubble fixed right-4 top-20 z-50 w-[min(22rem,calc(100vw-2rem))] overflow-hidden border border-moss bg-[#173a32] text-paper shadow-[0_18px_42px_rgba(28,44,38,0.24)]"
    >
      <div className="grid grid-cols-[2rem_1fr_1.75rem] items-start gap-3 px-4 py-4">
        <span
          aria-hidden="true"
          className="grid size-8 place-items-center border border-brass text-brass"
        >
          ↗
        </span>
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#e5b45f]">
            {label}
          </p>
          <p className="mt-2 text-sm leading-relaxed">
            {message}
          </p>
          <Link
            href={`/console/decisions/${encodeURIComponent(current.incident_id)}`}
            className="mt-2 inline-block font-mono text-[10px] uppercase tracking-[0.12em] underline underline-offset-4 hover:text-[#e5b45f]"
          >
            View decision →
          </Link>
        </div>
        <button
          type="button"
          onClick={() => setQueue((pending) => pending.slice(1))}
          aria-label="Dismiss Telegram notification"
          className="grid size-7 place-items-center text-base text-paper hover:text-[#e5b45f]"
        >
          ×
        </button>
      </div>
      <div className="telegram-sent-progress h-0.5 bg-brass" aria-hidden="true" />
    </aside>
  );
}
