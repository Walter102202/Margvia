# Margvia — four-minute demo video script

Constraints (PRD §3, §32): **max 4:00**, public YouTube/Vimeo, English, and it must show the problem, the value proposition, **unedited live execution**, and **visible proof the backend runs on Google Cloud** (Cloud Run/Cloud Trace/Logging on screen), plus the action ledger and cost summary evidence.

Primary story (PRD §23): the `weekly_autopilot` integrated scenario — Margvia owns an outcome over time. One individual scenario proves the reactive loop in depth; name the other six for breadth.

Recording rules: single unedited screen capture for the execution segments (cuts allowed *between* beats, never inside the proof-of-action segment); pre-seed with a freshly re-anchored seed store (`generate.py --anchor <now>`); rehearse the click path twice; keep the browser at 100% zoom with the GCP console logged in on a second tab.

---

## Beat sheet

### 0:00 – 0:25 — The problem (voiceover over storefront b-roll)

> "Running an online store is not one task — it's a coordination loop that never ends. Merchants check inventory, margins, conversion, campaigns and checkout every single day, decide what to change, change it by hand, and come back later to see if it worked. Dashboards show you the loop. Nobody runs it for you."

Screen: the Margvia demo storefront scrolling; quick flashes of a spreadsheet/notification chaos motif (stock imagery or the Console dashboard cards).

### 0:25 – 0:50 — The value proposition (Goal page)

> "Margvia is the Autonomous Commerce OS. You define the destination and the boundaries — once. Margvia operates the path, 24/7."

Screen (live): open **Set Goal**, type the objective sentence — *"Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts."* — show Gemini's compiled `GoalContract` as editable fields (margin floor, budget, allowed tools, risk constraints), and click **Confirm & Activate**.

> "From this moment, no more approvals are needed. The LLM proposes; deterministic code controls."

### 0:50 – 2:20 — Unedited proof of action (weekly_autopilot, accelerated)

Screen (live, uncut): Scenario Lab → `weekly_autopilot` → **Run**. Narrate over the live feed as the compressed seven-day week plays:

- ~0:55 — "Raw commerce events stream in — orders, sessions, checkouts. No event ever touches Gemini; deterministic detectors watch the aggregates." Point at DetectorRuns, including a **suppressed** one with its reason code: "It even records why it did *nothing*."
- ~1:10 — Inventory shock lands. "A viral spike threatens a stockout. Materiality gate passes, an incident opens, and a bounded ADK agent run starts: diagnose, plan two-to-four candidates, simulate each one, reject anything that breaks your constraints, audit, execute the best plan through typed, reversible tools." Show the plan executing and the storefront visibly changing (price/featured slot) in the other tab.
- ~1:35 — "Every action gets a verification window. Day three: the campaign Margvia launched turns unprofitable — verification catches it and forces a **replan**." Show the incident timeline stage flip.
- ~1:50 — "Day five: a checkout change *hurts* conversion. Verification says harmful — automatic **rollback**, before-state restored from the ledger." Show the rollback action in the ledger.
- ~2:10 — Final report: "Seven days, no human in the loop: three-plus material changes, one replan, one rollback, margin above 30%, budget respected, no stockout."

### 2:20 – 3:10 — Explainability: the causal trail and cost

Screen (live): open the incident's **trace view** in the Merchant Console.

> "Every material decision is reconstructable: the root event, the detector evidence, every candidate plan — including the rejected ones and the exact rule that rejected them — the simulation numbers, each tool call with before-and-after state, and the verification verdict. No hidden chain-of-thought, ever."

Scroll the timeline slowly: events → detector run → signal → diagnosis → candidates + policy rejections → actions → generated events → verification.

> "And because agents cost money: every Gemini call is metered — tokens from the response metadata, priced by a versioned catalog. Here's what this incident cost, and here's the whole goal, per day."

Show the model-calls panel (tokens + estimated cost) and `Goal costs`.

### 3:10 – 3:45 — Google Cloud proof

Screen (live): switch to the GCP console tab.

- Cloud Run: the four services (`commerce-api`, `signal-worker`, `agent-runtime`, `margvia-web`) with recent revisions and traffic.
- Click the **Cloud Trace deep link** from the plan detail page → the exact bounded trace of the run just watched: ADK agent spans, Vertex AI Gemini model calls, tool-execution spans crossing into commerce-api.
- One glance at Cloud Logging structured logs and Firestore collections (`actions`, `model_calls`).

> "This is the same run you just watched — Cloud Run, Firestore, Pub/Sub, Cloud Tasks, Cloud Scheduler, and Gemini 3.7 Flash on Vertex AI, traced end to end in Cloud Trace."

### 3:45 – 4:00 — Close

> "Seven reactive workflows, one integrated autonomous week, every decision audited and priced. Margvia — margin, via autonomy. The merchant owns the goal; Margvia runs the loop."

Screen: repo README + architecture diagram, then the Margvia wordmark with the hosted URL and repo URL.

---

## Shot checklist (must all appear)

- [ ] Problem + value proposition stated (§32)
- [ ] Goal typed in natural language → compiled contract → activation (last human touch)
- [ ] Unedited execution: raw events → detector (incl. one suppression) → incident → plan → tool changing the live storefront
- [ ] One replan and one rollback shown from verification
- [ ] Incident causal trail incl. rejected candidates + reason codes
- [ ] Model calls, tokens and estimated cost (incident + goal level)
- [ ] Cloud Run services + Cloud Trace of the shown run + Firestore/Logging glimpse
- [ ] ≤ 4:00 total, English, no PII, no third-party brand assets
