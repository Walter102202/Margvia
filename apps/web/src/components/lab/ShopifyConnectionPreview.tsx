"use client";

import { useEffect, useRef, useState } from "react";

import { Chip, LabButton } from "./ui";

const STEPS = [
  "Authorize Margvia",
  "Sync products, orders and inventory",
  "Start autonomous monitoring",
];

const FOCUSABLE_SELECTOR =
  'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

function ConnectModal({ onClose }: { onClose: () => void }) {
  const dialogRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    dialogRef.current?.focus();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
        return;
      }
      if (event.key !== "Tab") return;
      const dialog = dialogRef.current;
      if (!dialog) return;
      const focusable = dialog.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR);
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 px-4">
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="shopify-connect-modal-title"
        tabIndex={-1}
        className="w-full max-w-md rounded-md border border-line bg-paper p-5 shadow-lg"
      >
        <h2
          id="shopify-connect-modal-title"
          className="font-display text-xl font-medium text-ink"
        >
          Connect your Shopify store
        </h2>
        <ol className="mt-4 flex flex-col gap-2">
          {STEPS.map((step, index) => (
            <li key={step} className="flex items-baseline gap-2 text-sm text-ink">
              <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
                {index + 1}.
              </span>
              {step}
            </li>
          ))}
        </ol>
        <p className="mt-4 text-sm text-moss">
          Merchant self-service OAuth is coming soon. The current integration has already
          been validated with a development store.
        </p>
        <div className="mt-5 flex justify-end">
          <LabButton label="Close" onClick={onClose} primary />
        </div>
      </div>
    </div>
  );
}

export default function ShopifyConnectionPreview() {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);

  const close = () => {
    setOpen(false);
    triggerRef.current?.focus();
  };

  return (
    <section className="mt-6 rounded-md border border-line bg-linen/60 p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
            STORE CONNECTION
          </p>
          <h2 className="mt-1 font-display text-xl font-medium text-ink">
            Running with demo data
          </h2>
          <p className="mt-1 max-w-xl text-sm text-ink/80">
            Margvia can connect to Shopify to synchronize your catalog, orders and
            inventory. One-click merchant setup is coming next.
          </p>
        </div>
        <Chip tone="neutral">Coming soon</Chip>
      </div>
      <div className="mt-3">
        <button
          ref={triggerRef}
          type="button"
          onClick={() => setOpen(true)}
          className="rounded-sm border border-line bg-paper px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.16em] text-ink transition-colors hover:border-moss hover:text-moss"
        >
          Preview Shopify connection
        </button>
      </div>
      {open && <ConnectModal onClose={close} />}
    </section>
  );
}
