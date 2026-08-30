> **Superseded (2026-08-30).** Adopted by `Margvia_PRD_v4.0.md`: the compile rules are
> specified in §34.4 and §34.5; the thread requirements that are not built (missing facts in
> merchant language, the link to the replan the guidance caused) are a `Pending (v4)` callout in
> §22.3.1 with a row in Appendix A.5. Kept as the historical note; do not extend it — new deltas
> go to the "PRD notes (next revision)" list in `docs/reference.md`.

# PRD v3.2 — Candidate deltas

This file records product-contract changes discovered after PRD v3.1. It is not an
authoritative specification until the next PRD revision adopts each item.

## Merchant guidance must cause a new bounded decision

### Gap in v3.1

Sections 22.3.1 and 34.3–34.5 define the decision thread and the
`REQUEST_REPLAN` directive, but do not say how the Incident Directive Compiler
distinguishes broad decision guidance from an incomplete exact tool call. For
example, `Lower prices` could be treated as an `EXECUTE_ACTION` missing a SKU and
price, terminating at `NEEDS_CLARIFICATION` instead of informing a new decision.

The Console also needs to make terminal clarification details and the result of
the resulting replan visible enough that the merchant can tell how Margvia used
the message.

### Candidate contract

- A representable method, direction or strategy without exact action parameters
  compiles to `REQUEST_REPLAN` for `CURRENT_INCIDENT_NEXT_RUN`, using only typed
  `preferred_tools` and `excluded_tools` that the active goal permits.
- One exact action with a concrete target and parameters compiles to
  `EXECUTE_ACTION`.
- An unmistakably exact action that is missing required facts compiles to
  `NEEDS_CLARIFICATION`; genuinely unsupported or ambiguous intent keeps its
  existing terminal outcome.
- The planner receives the typed directive preferences, never the merchant's raw
  text. Simulation, goal policy, deterministic validation and Risk Auditor remain
  unchanged and retain final control.
- The thread should show message receipt, interpretation, replanning and the
  resulting decision. When clarification is required, it should render the
  missing facts in merchant language rather than only a generic status.

### Acceptance example

Given a blocked conversion incident whose active goal allows
`update_product_price`, `Baja los precios` is persisted in that incident's thread,
compiled to `REQUEST_REPLAN` with `update_product_price` preferred, and causes a
new bounded run on the same incident. Its result is visible in the thread and
decision story without bypassing the goal or policy gates.
