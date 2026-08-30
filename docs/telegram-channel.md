# Telegram outbound decision channel (flag-gated)

## Deviation notice

PRD v2.0 section 8 locks "External customer messaging" to *simulated campaign activation
… optional test email only after core completion*, and the Console incident thread is the
merchant's only inbox (section 22.3). This channel is a deliberate, documented extension:
when a decision leaves the product — an action executed, a rollback, or a block that needs
the merchant — the agent runtime also sends **one** plain-text message to a Telegram chat,
ending with a deep link into the Console. It is entirely behind settings that default off.
With the flag off, no Telegram code path runs and the run is byte-identical except that the
Console adapter is now actually invoked (`channel_delivery = AVAILABLE_IN_THREAD` is
persisted on the intervention request).

Principle (PRD section 7, principle 12): the channel is **fired by code on incident state
transitions**, never a tool the model can pick, and it never alters a decision. Every send
happens *after* the decision is persisted; a failed send is recorded as `FAILED` and stays
accounted for — no retries, no second message, no change to the run outcome.

## Current scope

Real when enabled:

- Exactly four trigger points, three of them in code that already existed:
  1. `ACTION_EXECUTED` — after a successful ActionExecutor run, once the incident is
     `MONITORING` and its verification is booked (`runner._announce_action`).
  2. `ROLLED_BACK` — after the verifier's rollback (`HARMFUL` / `POLICY_BREACH`), once the
     compensating `rollback_action` ledger rows exist (`verifier._announce_rollback`).
  3. `POLICY_BLOCKED` — through the existing `create_intervention_request(..., channel=)`,
     deep-linking to the incident's intervention thread. The thread already accepts
     directives, so the reply path is "open the link and answer in the Console".
  4. `STOCK_EXHAUSTED` — a business fact, not a decision: when a storefront purchase takes a
     SKU's available stock to 0 (`order.created` with `inventory_available_after == 0`), the
     signal worker publishes a `stock_exhausted` trigger and the runtime's push handler sends
     one "`<product> is sold out`" notice — no ADK run, no model call — naming the open
     inventory incident for that SKU (`opened_at`, status) and, when the ledger holds a
     `SUCCESS` `request_restock` row for it, the requested units and the lot's ETA
     (`notices.announce_stock_exhausted`). One notice per incident: the persisted
     `notifications[]` entry is the dedupe, so redeliveries and replays send nothing.
- Message text is a deterministic projection over persisted artifacts (PRD 24.10): the
  executed plan's typed steps, the verification's metric / expected direction / due time,
  the verdict and the reverted actions' ledger rows, the policy reason codes and evaluated
  values. No LLM call, no invented number. Plain text (no `parse_mode`), link preview off,
  5-second timeout, one `sendMessage` per message.
- The delivery outcome is persisted where the trace shows it: `incidents.notifications`
  (`{channel, status, external_ref, kind, at[, error]}` per attempt) for announcements,
  `intervention_requests.channel_delivery` for requests; the Console timeline renders the
  `notification_sent` stage.
- Telegram is **outbound only**: zero new write surface, no webhook, no bot commands.

Explicitly not implemented:

- Inbound replies, bot commands, or any Telegram-originated directive. Merchant input
  still enters only through the Console thread (`POST /v1/incidents/{id}/messages`).
- Retries, queues, or delivery guarantees beyond "one attempt, outcome persisted".
- A notice for `RECOVERABLE_FAILURE` (schema-failed run) or for `NO_ACTION` decisions;
  daily-review runs without an incident send nothing.
- A `STOCK_EXHAUSTED` notice when no open inventory incident names the SKU (the worker
  still publishes the trigger; the runtime logs `stock_exhausted.no_incident` and sends
  nothing — there is no store-level notification store to persist it on), and for scenario
  orders, which carry no `inventory_available_after` field.
- Per-merchant routing or multiple chats; one chat id per deployment.
- The commerce API's five-part story is not sent (services are separate deployables,
  PRD 19.7); the runtime sends its own smaller projection.

## Configuration

All settings use the `MARGVIA_` prefix. When `MARGVIA_TELEGRAM_ENABLED=true`, both secret
rows are required and startup fails with an actionable validation error if one is missing.

| Variable | Default | Meaning |
| --- | --- | --- |
| `MARGVIA_TELEGRAM_ENABLED` | `false` | select `TelegramChannel` instead of the Console thread adapter |
| `MARGVIA_TELEGRAM_BOT_TOKEN` | — | bot token from @BotFather; never commit |
| `MARGVIA_TELEGRAM_CHAT_ID` | — | chat or group id the bot posts to |
| `MARGVIA_CONSOLE_URL` | `http://localhost:3000` | base of the deep link `…/console/decisions/{incident_id}` |

Adapter selection lives in `services/agent_runtime/margvia_agents/app.py` (`build_channel`);
it is not a platform port, so `margvia_platform.factory` is untouched. On GCP, Terraform
sets `MARGVIA_TELEGRAM_ENABLED` and mounts the two values from Secret Manager onto the
`agent_runtime` service ONLY (`infra/terraform/run.tf`, count-gated on `telegram_enabled`);
the flag must never enter the env map shared by the three services, because every service
builds `Settings()` at boot and the validator would crash the ones without the secrets
(`tests/test_registry_sync.py` guards this). `MARGVIA_CONSOLE_URL` is shared and set to the
deployed web URL.

## Runbook

1. Create the bot: open a chat with **@BotFather**, send `/newbot`, follow the prompts and
   copy the token it returns.
2. Get the chat id: start a chat with the new bot (or add it to a group) and send any
   message, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and read
   `result[].message.chat.id` (group ids are negative).
3. Put the rows in the ignored `.env`:

   ```bash
   MARGVIA_TELEGRAM_ENABLED=true
   MARGVIA_TELEGRAM_BOT_TOKEN=123456:...
   MARGVIA_TELEGRAM_CHAT_ID=-100...
   MARGVIA_CONSOLE_URL=http://localhost:3000
   ```

4. Start the stack, seed it and run a scenario:

   ```bash
   uv run python scripts/dev_all.py
   pnpm --dir apps/web dev
   curl -X POST localhost:8001/v1/scenarios/conversion_drop/reset
   curl -X POST localhost:8001/v1/scenarios/conversion_drop/run
   ```

5. Expected proof:

   - one Telegram message "Margvia acted on a conversion drop" listing the executed steps
     and the verification plan, ending with `…/console/decisions/<incident_id>`;
   - the incident document carries `notifications: [{channel: "telegram", status: "SENT",
     external_ref: "<message_id>", kind: "ACTION_EXECUTED", ...}]`; on the Console decision
     page (`/console/decisions/<incident_id>`) the collapsed **Technical details** panel has
     a **Merchant notified** section listing one row per attempt
     (`ACTION_EXECUTED · telegram · SENT` plus the Telegram message id), and the
     `GET /v1/incidents/<id>/trace` timeline carries the same rows as `notification_sent`
     entries (an `ACTION_EXECUTED` notice after `verification_scheduled`, a `ROLLED_BACK`
     notice after the `verification_result` that caused it);
   - a blocked run (`weekly_autopilot` forces one) sends "Margvia needs your decision" with the
     reason codes, and `intervention_requests.channel_delivery` records the send;
   - with the bot token wrong, the run still completes with the same status and the incident
     records `status: "FAILED"` with the error text — the decision is unchanged.

On GCP, create the two secrets out of band (same as `MARGVIA_INTERNAL_TOKEN`, see
`infra/deploy/deploy.md`) and set `telegram_enabled = true` plus the two secret ids in the
Terraform variables; nothing is applied by this change.

## Secrets handling

1. Nothing secret enters the repository. Local values live only in `.env`, which is ignored.
   The bot token travels in the Bot API URL path (`/bot<token>/sendMessage`), so the adapter
   rewraps every failure as `TelegramSendError` carrying only the HTTP status and Telegram's
   `description` — that text is what gets persisted on the incident and shown in the Console —
   and the `httpx`/`httpcore` request loggers are kept at `WARNING` so the URL is never logged.
2. Repository/Cloud Run values belong in GitHub Actions secrets or Secret Manager. Set secret
   values interactively so they do not enter shell history:

   ```bash
   gh secret set MARGVIA_TELEGRAM_BOT_TOKEN
   gh secret set MARGVIA_TELEGRAM_CHAT_ID
   ```
