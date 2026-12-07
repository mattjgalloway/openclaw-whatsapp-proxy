# OpenClaw integration design and setup handoff

This document describes the integration contract, not a preconfigured account. Consult the installed OpenClaw version's hook documentation/schema. No particular host, agent, credential or network layout is assumed.

## Data flow and responsibilities

1. wacli sync maintains the live archive and signs a local loopback message webhook.
2. The reader verifies signatures, deduplicates references and reconciles wacli's change journal into its own durable inbox.
3. Optional forwarding consumes that inbox in bounded pages, filters YAML push:true chats, waits PUSH_INTERVAL_SECONDS between attempts and submits at most one reference batch/window to a configured HTTPS receiver.
4. The receiver decides whether to start model processing. HTTP ingress itself need not consume tokens.

The sender defaults to a short one-minute transport batch to absorb bursts. OpenClaw can apply household-specific filtering or longer aggregation independently; longer aggregation needs the durable queue/worker described below, provided as an optional Gateway-host integration, not automatically installed. With the simple example mapping each admitted sender batch still starts a turn.

Current sender batching is deliberately recipient-neutral: it limits requests/model admissions without requiring OpenClaw and works with other hook receivers. A one-minute window caps attempts per instance, not a global cap across instances. Empty push scope produces no turn. Backlog can delay messages; errors retry next window and may duplicate accepted work.

## Hooks do not inherently imply a model turn

The current intended mapping is a fixed agent action with deliver:false; admitted nonempty batches start isolated agent turns. deliver:false suppresses announcements, not model execution or permissions. Isolated session context is not a tool sandbox.

OpenClaw custom hooks can run a trusted local JS/TS transform before dispatch. Transforms receive payload/headers/url/path; returning null skips dispatch and returns204 when no actions remain, before an agent run. Returning an agent action or allowing the configured action continues admission. Keep unsafe external-content bypass disabled.

A transform may validate references, apply deterministic scope/type/time/threshold rules and fetch bounded data through the read-only API where configured. Reference-only payloads do not contain message text, so keyword filtering would require an explicit content fetch or a changed payload contract. Avoid arbitrary URLs/shell commands derived from events.

**Skipping is not queueing.** The sender treats any successful2xx, including204, as accepted and advances its cursor. A receiver that wants delayed batching must persist the event references *before* returning204 and have a separate deterministic scheduler/worker drain that queue. An in-memory debounce timer inside a request transform is not restart-safe. See [the optional durable receiver queue](../integrations/openclaw/README.md) for persistence and a one-minute headless worker. It requires separate installation. Transform exceptions/5xx leave the sender cursor unchanged for retry.

Thus two supported architectural choices are sender batching (implemented) and receiver-side durable queueing/deduplication (optional integration) with content-based filtering still to implement. Do not claim receiver filtering is active merely because OpenClaw supports transforms.

## Receiving-side checklist

- Pick an existing agent or a restricted separate agent explicitly with the operator. Do not silently create agents. Fix the mapping's agentId, deliver:false and untrusted wrapping rather than letting the caller choose routing/session/model/destination.
- Configure a dedicated ingress token, effective allowedAgentIds and allowRequestSessionKey:false. hooks.token configuration support differs from general SecretRef fields: verify installed schema; an unresolved environment reference can disable ingress while the Gateway stays up. Store-kind/env-kind entries are not necessarily injected into the Gateway's own process environment. Never print token values during diagnostics.
- Expose only the custom mapped HTTPS route on the intended private interface. Restrict source hosts/firewall, bound request size and POST method. Block generic /hooks/agent and /hooks/wake externally if not needed. Preserve unrelated existing routes/hooks. Do not publish bearer tokens in URLs.
- Decide whether the mapping uses a transform. The simplest validated mapping wraps the sender's message as untrusted data and starts a silent isolated agent turn. For conditional no-model processing, install a trusted module under OpenClaw's hooks transforms root and test null=>204/no-run behaviour before enabling production.
- Configure OPENCLAW_HOOK_URL, privately provide /data/hook_token readable by UID10001, select YAML push:true chats and interval, then recreate the container.

## Verify in distinct stages

1. Docker build and real CLI synthetic smoke. Pair privately, wait for bootstrap; list local chats and approve exposure scope.
2. Missing API token401, authenticated health200, unapproved chat403, scoped test message retrievable without posting other content.
3. Authenticated custom hook admission200 with runId; wrong/missing token401; unintended external routes blocked. Admission is not execution success.
4. Correlate that runId with terminal execution status/logs/session facts; verify no external announcement. Never invent a completed run from HTTP200 alone.
5. A new operator-authored WhatsApp test in a YAML push:true chat reaches inbox, waits the configured window, generates one expected batch and one intended silent turn. Test no events/no turn, search-only chat/no turn and a burst/batched turn.
6. Restart/retry preserves cursor/dedup. Consider uncertain acceptance and credential rotation. Decide retention/backups before long-term unattended use.

## Optional installable skill

An OpenClaw setup skill could later wrap this documentation: explain the architecture, inspect schema/network, ask for deployment-specific facts, generate a reviewable mapping/transform, guide private token transfer and run bounded acceptance tests. Keep the generic contract here as source of truth; do not duplicate it into an independently drifting skill. Do not ship a skill until the setup flow is verified and a supported installation mechanism/version is selected.

References: https://docs.openclaw.ai/gateway/config-hooks and https://docs.openclaw.ai/automation/cron-jobs/webhooks . Installed documentation is authoritative for the deployed version.

## Concrete mapping example

`hooks.example.json` illustrates a fixed `/hooks/whatsapp` mapping for an existing `main` agent; change the agent ID to your intended configured agent. Merge it carefully with existing hooks rather than replacing unrelated mappings. `WHATSAPP_PROXY_HOOK_TOKEN` must be a strong dedicated token resolved in the actual Gateway process environment. It is not automatically supplied just because a similarly named store entry exists. Inspect the installed schema before applying this illustrative snippet.

Do not enable the endpoint until the private HTTPS route/source restrictions are ready. Set the proxy's OPENCLAW_HOOK_URL to that exact mapped URL and privately copy the matching token into its data directory. No receiver transform or durable receiver-side queue is installed by this example. The target agent retains its normal tools: choose a restricted agent if you require stronger separation, and explain the trade-off to the operator first.
