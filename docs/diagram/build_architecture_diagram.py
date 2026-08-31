"""Generate the Devpost architecture diagram (docs/architecture-diagram.svg|html).

One figure, one claim: raw commerce events never reach the model; the model only
proposes inside bounded, explicitly triggered runs, and deterministic code
controls every mutation that reaches the merchant's store.

Run:  uv run python docs/diagram/build_architecture_diagram.py

The script writes the SVG (embedded by docs/architecture.md) and an HTML page.
The PNG uploaded to Devpost is a screenshot of that HTML page — see the note in
docs/architecture.md; nothing here rasterises, so the repository needs no
headless-browser dependency.
"""

from __future__ import annotations

import pathlib

W, H = 1700, 1120

INK, MUTED = "#0b1220", "#5b6b7f"
BOX_S, BOX_F = "#cbd5e1", "#ffffff"
CONT_S, CONT_F = "#d7dee8", "#f6f8fb"
MODEL_S, MODEL_F, MODEL_T = "#1a73e8", "#e8f0fe", "#174ea6"
CTRL_S, CTRL_F, CTRL_T = "#0b8043", "#e6f4ea", "#0b6b39"
EXT_S, EXT_F = "#94a3b8", "#f8fafc"

FONT = "Inter, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
out: list[str] = []


def esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=13, weight=400, fill=INK, anchor="start"):
    out.append(
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
        f'text-anchor="{anchor}">{esc(s)}</text>'
    )


def box(x, y, w, h, title, subs=(), kind="code", title_size=14):
    stroke, fill, tcol = BOX_S, BOX_F, INK
    dash = ""
    if kind == "model":
        stroke, fill, tcol = MODEL_S, MODEL_F, MODEL_T
    elif kind == "ctrl":
        stroke, fill, tcol = CTRL_S, CTRL_F, CTRL_T
    elif kind == "ext":
        stroke, fill = EXT_S, EXT_F
        dash = ' stroke-dasharray="5 4"'
    out.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="1.6"{dash}/>'
    )
    cy = y + 24
    text(x + 14, cy, title, size=title_size, weight=650, fill=tcol)
    for i, s in enumerate(subs):
        text(x + 14, cy + 19 + i * 15, s, size=11.5, fill=MUTED)


def arrow(x1, y1, x2, y2, label=None, lx=None, ly=None, dashed=False, color=None):
    c = color or "#334155"
    d = ' stroke-dasharray="5 4"' if dashed else ""
    out.append(
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{c}" stroke-width="1.7"'
        f'{d} marker-end="url(#ah)"/>'
    )
    if label:
        text(
            lx if lx is not None else (x1 + x2) / 2,
            ly if ly is not None else y1 - 8,
            label,
            size=11,
            fill=MUTED,
            anchor="middle",
        )


def poly(points, dashed=False, color=None):
    c = color or "#334155"
    d = ' stroke-dasharray="5 4"' if dashed else ""
    pts = " ".join(f"{x},{y}" for x, y in points)
    out.append(
        f'<polyline points="{pts}" fill="none" stroke="{c}" stroke-width="1.7"{d} '
        f'marker-end="url(#ah)"/>'
    )


# ---------------------------------------------------------------- header
text(48, 58, "Margvia — autonomous commerce operator", size=30, weight=700)
text(
    48,
    86,
    "The LLM proposes; deterministic code controls. Deployed on Google Cloud, us-central1.",
    size=15,
    fill=MUTED,
)

legend = [
    (MODEL_S, MODEL_F, "Gemini 3.7 Flash · Vertex AI — proposes"),
    (CTRL_S, CTRL_F, "Deterministic control — can veto or reverse"),
    (BOX_S, BOX_F, "Deterministic code · data"),
]
for i, (s, f, lab) in enumerate(legend):
    y = 40 + i * 22
    out.append(
        f'<rect x="1230" y="{y}" width="13" height="13" rx="3" fill="{f}" '
        f'stroke="{s}" stroke-width="1.6"/>'
    )
    text(1252, y + 11, lab, size=11.5, fill=MUTED)

# ---------------------------------------------------------------- cloud container
out.append(
    f'<rect x="270" y="140" width="1382" height="878" rx="14" fill="{CONT_F}" '
    f'stroke="{CONT_S}" stroke-width="1.6"/>'
)
text(1636, 166, "Google Cloud · us-central1", size=12.5, weight=650, fill=MUTED, anchor="end")

# ---------------------------------------------------------------- outside actors
box(48, 170, 190, 84, "Merchant",
    ["states one goal and its", "boundaries — confirmed once,", "then no per-action approval"], kind="ext")
box(48, 274, 190, 86, "Shopify store",
    ["inbound webhooks:", "orders · checkouts · inventory", "catalog: reconciliation pull"], kind="ext")
box(48, 764, 190, 92, "Shopify store",
    ["outbound Admin API:", "every write applied here", "BEFORE the local record"], kind="ext")
out.append(
    f'<line x1="143" y1="360" x2="143" y2="764" stroke="{EXT_S}" '
    f'stroke-width="1.3" stroke-dasharray="3 5"/>'
)
text(138, 562, "same store", size=11, fill=MUTED, anchor="end")

# ---------------------------------------------------------------- lane 1 (perception)
text(300, 168, "1 · PERCEPTION — deterministic. No raw event ever reaches the model.",
     size=12.5, weight=650, fill=MUTED)
box(300, 185, 200, 86, "margvia-web", ["Cloud Run · Next.js", "Console · Storefront · Lab"])
box(540, 185, 230, 86, "commerce_api", ["Cloud Run · FastAPI", "source of truth · Tool Gateway"])
box(810, 185, 150, 86, "Pub/Sub", ["commerce-events"])
box(1000, 185, 230, 86, "signal_worker", ["Cloud Run · state aggregates", "7 deterministic detectors"])
box(1270, 185, 170, 86, "Materiality gate", ["goal-relevant and", "economically material?"], kind="ctrl")
box(1480, 185, 150, 86, "Pub/Sub", ["business-signals"])

for x1, x2 in [(500, 540), (770, 810), (960, 1000), (1230, 1270), (1440, 1480)]:
    arrow(x1, 228, x2, 228)
arrow(238, 212, 300, 212)
poly([(238, 317), (600, 317), (600, 271)])
text(612, 313, "webhooks", size=11, fill=MUTED)

box(1245, 296, 220, 58, "Suppressed",
    ["DetectorRun still persisted with", "a reason code — zero model cost"])
arrow(1355, 271, 1355, 296)

# ---------------------------------------------------------------- lane 2 (decision)
text(300, 380,
     "2 · DECISION — agent_runtime (Cloud Run): one bounded Google ADK graph per run",
     size=12.5, weight=650, fill=MUTED)

out.append(
    f'<rect x="300" y="392" width="1330" height="80" rx="9" fill="#ffffff" '
    f'stroke="{CONT_S}" stroke-width="1.6"/>'
)
text(314, 412, "A bounded decision run starts five ways — never from a raw event",
     size=12, weight=650, fill=INK)
text(314, 430,
     "material signal (Pub/Sub business-signals) · goal activated · daily review "
     "(Cloud Scheduler → PRD 9.3 gate) · verifier replan · merchant directive (Console)",
     size=11.5, fill=MUTED)
text(314, 447,
     "The Objective Compiler is a separate workflow, not part of this graph: it runs during goal "
     "intake, before activation, as many times as the merchant refines the sentence.",
     size=11.5, fill=MUTED)
text(314, 464,
     "A daily review the deterministic PRD 9.3 gate suppresses never reaches these stages — the "
     "MorningBriefWriter still runs, so the merchant is always told how the store is doing.",
     size=11.5, fill=MUTED)
arrow(1555, 271, 1555, 392)
arrow(965, 472, 965, 488)

out.append(
    f'<rect x="300" y="488" width="1330" height="230" rx="11" fill="#ffffff" '
    f'stroke="{CONT_S}" stroke-width="1.6"/>'
)

nodes = [
    ("LoadContext", ["goal, snapshot,", "evidence, eligible tools"], "code"),
    ("CommerceDirector", ["diagnosis and urgency", "for THIS goal"], "model"),
    ("ActionPlanner", ["2–4 candidate plans ·", "NO_ACTION always offered"], "model"),
    ("Simulation", ["Monte Carlo, seeded by", "business identity"], "code"),
    ("Policy gate", ["9 hard rules the model", "cannot override"], "ctrl"),
    ("RiskAuditor", ["removes candidates,", "never resurrects one"], "model"),
    ("Ranking", ["deterministic selection", "· ≤ 3 steps"], "code"),
]
for i, (t, s, k) in enumerate(nodes):
    x = 320 + i * 185
    box(x, 538, 170, 80, t, s, kind=k, title_size=13)
    if i:
        arrow(x - 15, 578, x, 578)

box(505, 646, 1125, 52, "Vertex AI · gemini-3.7-flash",
    ["strict Pydantic schema on every stage of this graph · exactly one repair retry · "
     "then the run fails closed and no tool executes"], kind="model", title_size=13)
for cx in (590, 775, 1330):
    out.append(
        f'<line x1="{cx}" y1="618" x2="{cx}" y2="646" stroke="{MODEL_S}" '
        f'stroke-width="1.5" stroke-dasharray="4 4"/>'
    )

# ---------------------------------------------------------------- lane 3 (execution)
text(300, 730,
     "3 · EXECUTION AND PROOF — deterministic. Every forward mutation is typed, idempotent and "
     "reversible; the rollback tool itself is the one that has no reversal.",
     size=12.5, weight=650, fill=MUTED)
poly([(1515, 718), (1515, 746), (425, 746), (425, 764)])
out.append(f'<rect x="888" y="738" width="124" height="16" fill="{CONT_F}"/>')
text(950, 750, "selected plan", size=11, fill=MUTED, anchor="middle")

box(300, 764, 250, 92, "Tool Gateway",
    ["14 typed tools · idempotency keys", "before/after state on every write"])
box(590, 764, 230, 92, "Action ledger + plans",
    ["actions: before/after state,", "constraint eval, rollback payload",
     "plans: rejected + not selected"])
box(860, 764, 200, 92, "Cloud Tasks",
    ["verification scheduled after", "the observation window"])
box(1100, 764, 220, 92, "Verifier",
    ["verdict: deterministic", "metric read — no model", "+ VerifierSummary narrates it"], kind="ctrl")
box(1370, 764, 260, 92, "maintain · replan · rollback",
    ["a harmful change is reversed", "automatically — Shopify first"], kind="ctrl")

for x1, x2 in [(550, 590), (820, 860), (1060, 1100), (1320, 1370)]:
    arrow(x1, 810, x2, 810)
arrow(300, 810, 240, 810)
poly([(1560, 764), (1560, 720)], dashed=True)
text(1588, 746, "replan ≤ 2", size=11, fill=MUTED, anchor="middle")

# ---------------------------------------------------------------- platform band
text(300, 888,
     "PLATFORM — ports and adapters: the same application code, adapters chosen by environment variable",
     size=12.5, weight=650, fill=MUTED)
platform = [
    ("Firestore", ["business audit source of truth", "_version optimistic concurrency"]),
    ("Pub/Sub · 3 topics", ["commerce-events · business-signals", "agent-run-events"]),
    ("Cloud Tasks · 3 queues", ["verification · merchant", "instructions · retries"]),
    ("Cloud Scheduler + Secret Manager", ["daily review: emits goal.daily_review_due", "internal service token"]),
    ("Cloud Trace · Logging · Monitoring", ["best-effort telemetry — it can never", "block or alter a decision"]),
]
for i, (t, s) in enumerate(platform):
    box(300 + i * 270, 902, 250, 92, t, s, title_size=12.5)

# ---------------------------------------------------------------- footer
text(48, 1056,
     "Local mode runs the identical code path with an in-memory store, an HTTP Pub/Sub-push bus and an "
     "asyncio queue: connecting Google Cloud was configuration, not development.",
     size=12.5, fill=MUTED)
text(48, 1078, "Live: https://margvia-web-fzmgszmvqq-uc.a.run.app", size=12.5, fill=MUTED, weight=650)

ARIA = (
    "Margvia architecture. Raw commerce events from the storefront and from Shopify webhooks are "
    "processed by deterministic services and seven detectors on Cloud Run, and never reach the model. "
    "A bounded decision run starts five ways: a material signal published to Pub/Sub business-signals, "
    "goal activation, the daily review triggered by Cloud Scheduler through a deterministic gate, a "
    "replan raised by the verifier, and a merchant directive from the Console. The Objective Compiler "
    "is a separate workflow that runs during goal intake, before activation, as many times as the "
    "merchant refines the sentence. A daily review suppressed by the deterministic gate never reaches the planning stages, though the morning brief is still written. Inside the run, Gemini 3.7 Flash on Vertex AI diagnoses, plans and audits, "
    "while a deterministic simulation, a nine-rule policy gate, deterministic ranking and a verifier "
    "control what reaches the store, with rollback reversing Shopify before the local record. The "
    "verification verdict is computed deterministically; a separate VerifierSummary model stage only "
    "narrates it."
)

svg = (
    f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" xmlns="http://www.w3.org/2000/svg" '
    f'role="img" aria-label="{ARIA}" font-family="{FONT}">'
    f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
    f'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#334155"/></marker></defs>'
    f'<rect width="{W}" height="{H}" fill="#ffffff"/>' + "".join(out) + "</svg>"
)

html = (
    '<meta charset="utf-8">\n'
    "<title>Margvia — architecture</title>\n"
    "<style>body{margin:0;background:#fff}svg{display:block;width:100%;height:auto}</style>\n"
    + svg
    + "\n"
)

root = pathlib.Path(__file__).resolve().parents[2]
(root / "docs" / "architecture-diagram.html").write_text(html, encoding="utf-8")
(root / "docs" / "architecture-diagram.svg").write_text(
    '<?xml version="1.0" encoding="UTF-8"?>\n' + svg + "\n", encoding="utf-8"
)
print("wrote docs/architecture-diagram.html and docs/architecture-diagram.svg")
