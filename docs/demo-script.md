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

Screen (live): open **Goal**, type the objective sentence — *"Maximize revenue this
week while maintaining gross margin above 30%, spending no more than $300 on
marketing, and avoiding stockouts."* — show **What Margvia understood**,
**Boundaries Margvia must respect** and **What Margvia may change**, then click
**Activate Margvia** and confirm.

> "From this moment, no more approvals are needed. The LLM proposes; deterministic code controls."

### 0:50 – 2:20 — Unedited proof of action (weekly_autopilot, accelerated)

Screen (live, uncut): Scenario Lab → **Weekly autopilot**. Point out `Situation`,
`Why it matters`, `What to watch` and `Success looks like`, then click **Prepare
scenario** → **Run automatically**. Narrate over the business story as the compressed
seven-day week plays:

- ~0:55 — "Customers buy, browse and reach checkout. Margvia combines that activity
  into a readable business picture; no event ever touches Gemini." Point at the
  aggregated **Business activity** and the stage rail. Save detector proof for the
  technical-details beat.
- ~1:10 — Inventory shock lands. Read the on-screen story: what happened, the
  revenue/availability impact, the exact selected change and its expected effect. Show
  the five-stage rail advance from **Situation found** to **Change live**, then open the
  storefront proof link.
- ~1:35 — "Every action gets measured. Day three: the campaign turns unprofitable;
  Margvia explains why it matters, adjusts its strategy and records the next check."
  Show the decision chapter inside Day 3.
- ~1:50 — "Day five: a checkout change *hurts* conversion. Verification says harmful — automatic **rollback**, before-state restored from the ledger." Show the rollback action in the ledger.
- ~2:10 — Final report: "Seven days, no human in the loop: three-plus material changes, one replan, one rollback, margin above 30%, budget respected, no stockout."

### 2:20 – 3:10 — Explainability: the causal trail and cost

Screen (live): open **Decisions** in the Merchant Console. Scan several simultaneous
stories in the left rail, then select the inventory decision.

Read the five sections on screen in order. Expand **Technical details** only after the
business explanation is clear.

> "Every material decision is reconstructable: the root event, the detector evidence, every candidate plan — including the rejected ones and the exact rule that rejected them — the simulation numbers, each tool call with before-and-after state, and the verification verdict. No hidden chain-of-thought, ever."

Scroll the timeline slowly: events → detector run → signal → diagnosis → candidates + policy rejections → actions → generated events → verification.

> "And because agents cost money: every Gemini call is metered — tokens from the response metadata, priced by a versioned catalog. Here's what this incident cost, and here's the whole goal, per day."

Show the model-calls panel (tokens + estimated cost) and `Goal costs`.

### 3:10 – 3:45 — Google Cloud proof

Screen (live): switch to the GCP console tab.

- Cloud Run: the four services (`commerce-api`, `signal-worker`, `agent-runtime`, `margvia-web`) with recent revisions and traffic.
- In **Technical details**, show Evidence, Alternatives, Policy checks, Actions,
  Verification, Model usage and Raw events, then click the **Cloud Trace** link for the
  exact bounded run just watched.
- One glance at Cloud Logging structured logs and Firestore collections (`actions`, `model_calls`).

> "This is the same run you just watched — Cloud Run, Firestore, Pub/Sub, Cloud Tasks, Cloud Scheduler, and Gemini 3.7 Flash on Vertex AI, traced end to end in Cloud Trace."

### 3:45 – 4:00 — Close

> "Seven reactive workflows, one integrated autonomous week, every decision audited and priced. Margvia — margin, via autonomy. The merchant owns the goal; Margvia runs the loop."

Screen: repo README + architecture diagram, then the Margvia wordmark with the hosted URL and repo URL.

---

## Shot checklist (must all appear)

- [ ] Problem + value proposition stated (§32)
- [ ] Goal typed in natural language → compiled contract → activation (last human touch)
- [ ] Unedited execution of one story's chain: Activity detected → Situation found → Decision made → Change live → Result measured
- [ ] One complete decision story: what happened → why it matters → decision → change → result
- [ ] Storefront proof link after a successful visible change
- [ ] Technical details expanded after the merchant story, including one suppressed detector evaluation
- [ ] One replan and one rollback shown from verification
- [ ] Incident causal trail incl. rejected candidates + reason codes
- [ ] Model calls, tokens and estimated cost (incident + goal level)
- [ ] Cloud Run services + Cloud Trace of the shown run + Firestore/Logging glimpse
- [ ] ≤ 4:00 total, English, no PII, no third-party brand assets
