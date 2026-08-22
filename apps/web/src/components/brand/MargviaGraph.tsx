/**
 * The mark at full detail — the version that only works large. Around the M
 * sit the parts that make it the pipeline rather than a monogram: the 24/7
 * cycle arc, the signal wave running through the hub, and the dotted line
 * dropping to the three stations the agent acts on (stock, price, cart).
 *
 * Used once, as the watermark behind the storefront hero. Everything ambient
 * lives in one group so it can fade in after the M has drawn itself.
 *
 * Server component, animated purely by CSS (`.mark-*` / `.graph-ambient` in
 * globals.css). Caller sets the overall presence with an opacity utility.
 */

interface MargviaGraphProps {
  /** Rendered width in px; height follows the 112:120 viewBox. */
  width?: number;
  /** Draw the graph in on first paint. */
  animate?: boolean;
  className?: string;
}

export default function MargviaGraph({
  width = 620,
  animate = true,
  className = "",
}: MargviaGraphProps) {
  return (
    <svg
      viewBox="0 0 112 120"
      width={width}
      height={Math.round((width * 120) / 112)}
      fill="none"
      aria-hidden="true"
      className={className}
    >
      <g
        className={animate ? "graph-ambient" : undefined}
        opacity={animate ? undefined : 0.62}
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        {/* Signal wave: raw events crossing the operator. */}
        <path
          d="M8 51C18 39 27 63 39 50C48 40 54 42 58 48C64 57 70 58 78 51C88 42 95 56 104 49"
          stroke="var(--moss)"
          strokeWidth="1.8"
        />
        {/* The 24/7 cycle. */}
        <path
          d="M37.2 41.2A20 20 0 0 1 74.8 41.2"
          stroke="var(--ink)"
          strokeWidth="1.6"
          strokeDasharray="2.6 3.4"
        />
        <path d="M41.4 39.4L37 41.4L38.8 45.8" stroke="var(--ink)" strokeWidth="1.6" />
        <path d="M70.6 39.4L75 41.4L73.2 45.8" stroke="var(--ink)" strokeWidth="1.6" />
        <text
          x="56"
          y="35.5"
          textAnchor="middle"
          fontFamily="var(--font-spline-mono), ui-monospace, monospace"
          fontSize="7.5"
          letterSpacing="0.3"
          fill="var(--moss)"
        >
          24/7
        </text>
        {/* Hub down to the pipeline, and along it. */}
        <path d="M56 59V86" stroke="var(--ink)" strokeWidth="2" strokeDasharray="0.1 4.6" />
        <path d="M32.5 100H45.5" stroke="var(--ink)" strokeWidth="2" strokeDasharray="0.1 4" />
        <path d="M66.5 100H79.5" stroke="var(--ink)" strokeWidth="2" strokeDasharray="0.1 4" />
        {/* Stations: stock, price, cart. */}
        <g fill="var(--paper)" stroke="var(--ink)" strokeWidth="2">
          <circle cx="22" cy="100" r="10" />
          <circle cx="56" cy="100" r="10" />
          <circle cx="90" cy="100" r="10" />
        </g>
        <g stroke="var(--ink)" strokeWidth="1.6">
          <path d="M17.6 96.4H26.4V103.6H17.6Z" />
          <path d="M17.6 99.2H26.4" />
          <path d="M22 96.4V99.2" />
          <path d="M60.6 95.4H56.6L51.6 100.4L55.6 104.4L60.6 99.4V95.4Z" />
          <path d="M85.4 96.8H87.2L89 103.2H94.4" />
          <path d="M87.9 98.6H95L94 101.9H88.8" />
        </g>
        <circle cx="58.4" cy="97.6" r="1" fill="var(--ink)" />
        <circle cx="89.8" cy="105" r="1.05" fill="var(--ink)" />
        <circle cx="93.6" cy="105" r="1.05" fill="var(--ink)" />
      </g>

      {/* Same M as the nav mark, at graph scale. */}
      <path
        d="M30 62L30 22L56 48"
        pathLength="1"
        stroke="var(--ink)"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={animate ? "mark-stroke" : undefined}
      />
      <path
        d="M56 48L82 22L82 62"
        pathLength="1"
        stroke="var(--moss)"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={animate ? "mark-stroke mark-stroke--late" : undefined}
      />
      <g className={animate ? "mark-nodes" : undefined}>
        <circle cx="30" cy="62" r="5" fill="var(--ink)" />
        <circle cx="30" cy="22" r="5" fill="var(--ink)" />
        <circle cx="82" cy="22" r="5" fill="var(--moss)" />
        <circle cx="82" cy="62" r="5" fill="var(--moss)" />
      </g>
      <g className={animate ? "mark-hub" : undefined}>
        <circle
          cx="56"
          cy="48"
          r="11"
          fill="var(--paper)"
          stroke="var(--ink)"
          strokeWidth="2.6"
          opacity="0.62"
        />
        <circle cx="56" cy="48" r="6.4" fill="var(--moss)" opacity="0.9" />
        <circle cx="56" cy="48" r="2.6" fill="var(--paper)" />
      </g>
    </svg>
  );
}
