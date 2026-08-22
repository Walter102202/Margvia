/**
 * The Margvia mark: a node graph that is also an M — two stems, a valley, four
 * nodes, and the operator hub sitting on the vertex. Redrawn as vector from
 * `logo-margvia.png`; the 1.1 MB raster stays at the repo root and never ships.
 *
 * Two rules carry the small sizes, both encoded in `weightsFor`:
 *  - the stroke thickens as the mark shrinks while the node radius barely moves.
 *    Grow both together and the solid discs swallow the M.
 *  - below 28px the hub's light centre is dropped — it lands under a pixel.
 *
 * Server component: the draw-in is pure CSS (`.mark-*` in globals.css), so this
 * adds no JavaScript and honours `prefers-reduced-motion` without a hook.
 */

interface MargviaMarkProps {
  /** Rendered size in px; drives the optical weight ramp. */
  size?: number;
  /** Trace the mark in on first paint. */
  animate?: boolean;
  className?: string;
}

interface Weights {
  stroke: number;
  node: number;
  /** Hub: outer radius, its ring weight, the moss core, the light centre. */
  hub: number;
  ring: number;
  core: number;
  /** 0 drops the light centre entirely. */
  pupil: number;
}

function weightsFor(size: number): Weights {
  if (size >= 72) return { stroke: 3, node: 4.2, hub: 8.5, ring: 2.6, core: 5, pupil: 2 };
  if (size >= 40) return { stroke: 3.2, node: 4.2, hub: 8.6, ring: 2.8, core: 4.9, pupil: 2 };
  if (size >= 28) return { stroke: 3.4, node: 4.3, hub: 8.7, ring: 2.9, core: 4.7, pupil: 0 };
  if (size >= 22) return { stroke: 3.6, node: 4.3, hub: 8.8, ring: 3, core: 4.6, pupil: 0 };
  return { stroke: 3.8, node: 4.4, hub: 9, ring: 3.2, core: 4.4, pupil: 0 };
}

export default function MargviaMark({
  size = 24,
  animate = true,
  className = "",
}: MargviaMarkProps) {
  const w = weightsFor(size);

  return (
    <svg
      viewBox="0 0 64 64"
      width={size}
      height={size}
      fill="none"
      aria-hidden="true"
      className={className}
    >
      {/* One continuous M, split in two so the left half can carry ink and the
          right moss — the original art's navy-to-teal cut. */}
      <path
        d="M16 50L16 14L32 36"
        pathLength="1"
        stroke="var(--ink)"
        strokeWidth={w.stroke}
        strokeLinecap="round"
        strokeLinejoin="round"
        className={animate ? "mark-stroke" : undefined}
      />
      <path
        d="M32 36L48 14L48 50"
        pathLength="1"
        stroke="var(--moss)"
        strokeWidth={w.stroke}
        strokeLinecap="round"
        strokeLinejoin="round"
        className={animate ? "mark-stroke mark-stroke--late" : undefined}
      />
      {/* Node order follows the trace, so they land in the order it drew them. */}
      <g className={animate ? "mark-nodes" : undefined}>
        <circle cx="16" cy="50" r={w.node} fill="var(--ink)" />
        <circle cx="16" cy="14" r={w.node} fill="var(--ink)" />
        <circle cx="48" cy="14" r={w.node} fill="var(--moss)" />
        <circle cx="48" cy="50" r={w.node} fill="var(--moss)" />
      </g>
      {/* Drawn last: the filled hub covers the V's vertex, which is what lets
          the ring read as a ring instead of a circle crossed by two strokes.
          `--mark-bg` lets a caller on a linen panel match the fill. */}
      <g className={animate ? "mark-hub" : undefined}>
        <circle
          cx="32"
          cy="36"
          r={w.hub}
          fill="var(--mark-bg, var(--paper))"
          stroke="var(--ink)"
          strokeWidth={w.ring}
        />
        <circle cx="32" cy="36" r={w.core} fill="var(--moss)" />
        {w.pupil > 0 && (
          <circle cx="32" cy="36" r={w.pupil} fill="var(--mark-bg, var(--paper))" />
        )}
      </g>
    </svg>
  );
}
