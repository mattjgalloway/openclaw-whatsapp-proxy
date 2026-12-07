# Optional model-free OpenClaw receiver queue

This code runs on the **OpenClaw Gateway host**, not inside the WhatsApp proxy. It requires Python 3 with SQLite, Node, a supported hooks transform loader and a host scheduler. Default receiver dispatch interval: **60 seconds**. The proxy's PUSH_INTERVAL_SECONDS is independent.

## Flow

The authenticated custom hook invokes ingress.mjs, which runs the fixed receiver.py ingestion command with JSON on stdin. The script validates exact configured chat scope and message identifiers, drops all incoming prose/extra fields, and commits unique chat/message references to a private SQLite database. Only after persistence does the transform return null: HTTP 204 and **no model run**. Exceptions return 500, allowing sender retry. Both released legacy message payloads and optional structured `references` arrays are accepted.

A host cron invokes `receiver.py drain` every minute. Empty queue: no HTTP request, credential lookup, model call or log output. The receiver obtains policy only for ingress and nonempty drains; policy failure leaves references/cursors pending for retry with no permissive fallback. Nonempty: select at most 100 refs, persist the batch body/id, and submit one fixed silent isolated agent action to loopback `/hooks/agent`. At most one attempt per configured interval; cron resolution adds up to one minute of latency. Failed attempts retain their exact batch/id for retry unless policy revokes a reference: then unsent affected bodies are retired, revoked refs retained as dedup-only, and still-allowed refs rebatched. Already-admitted runs cannot be revoked. A separate worker lock prevents overlapping drains, while ingress remains writable.

Dedup survives process/Gateway restarts. It does **not** guarantee exactly-once model execution: Gateway idempotency is bounded and in-memory; uncertain admission followed by Gateway restart can duplicate a turn. HTTP200/runId proves admission, not successful model execution. Inspect completion logs separately. Accepted refs/batches remain as dedup history with no automatic pruning; define a retention policy and monitor disk usage. Pending capacity is 50,000 refs; overflow fails ingress rather than acknowledging dropped data. A failed model run after admission is not automatically reprocessed.

## Installation (agent/operator)

1. Inspect the installed hook schema/docs and existing mapping/schedulers. Preserve unrelated configuration. Use an existing agent chosen by the operator, not an automatically created one. Explain that isolated context does not restrict its tools.
2. Create a private instance directory under `~/.openclaw/hooks/transforms/`, e.g. `whatsapp-account/`. Copy ingress.mjs and receiver.py there. Copy receiver-config.example.json to **receiver-config.json**, then fill in a fixed authenticated proxy `scope_url` ending in `/chats`, its account-specific `api_token_env_name`, a private absolute queue_path, fixed agent_id, local Gateway port and hook-token store name. This API mode requires the configured-chat endpoint in proxy 0.2.0 or newer. Never commit this installed file. Use separate directories/databases for accounts. The proxy YAML policy is the source of truth: only `push:true` chats are admitted, and scope is fetched again before nonempty dispatch. No local JID list is needed. `scope_url` is required; no local chat-list fallback is supported. An unapproved incoming chat rejects the entire batch and leaves the sender cursor pending. Directory0700, config/database0600; no message bodies or tokens in the queue.
3. This reference dispatcher uses existing **env-kind** API and hook tokens through `openclaw secrets store get NAME --plain`, captured privately inside the worker. Secret-kind entries are not readable this way. If your installation uses protected credentials, adapt to its supported egress consumer before activating; do not print or downgrade credentials. No token is passed on a command line or persisted in this config.
4. Run `python3 /absolute/instance/receiver.py status` and `drain` against an empty queue. Verify no model call. Add a transform field to the existing fixed custom mapping, e.g. `"transform":{"module":"whatsapp-account/ingress.mjs"}` relative to transformsDir. Keep fixed agent routing, deliver:false, untrusted wrapping and caller-key restrictions. Reload through the supported config mechanism. Sender URL/token stay unchanged. Keep generic `/hooks/agent` and `/hooks/wake` blocked externally; only the trusted host worker uses loopback `/hooks/agent`.
5. Preserve existing crontab entries and install exactly one line per instance:

```cron
* * * * * /usr/bin/python3 /absolute/instance/receiver.py drain >/dev/null 2>&1
```

Ensure cron can find the `openclaw` CLI via its PATH. Set `log_path` in the private receiver config. The receiver owns size rotation: 1 MiB current file plus 3 backups, serialized across processes. If config cannot be loaded, errors use a similarly rotated receiver.log beside the config. Logs contain batch/run IDs or exception *type*, never raw event content. Do not append cron stdout/stderr to an unbounded file; use the shown null redirection and monitor the bounded internal log. Worker errors exit nonzero and retain pending events; no automatic failure-alert/model watcher is installed by these files. Do not leave null ingress active without a working drain schedule.

6. Post an approved synthetic reference twice through the custom route. Both requests must return204; status must show one retained reference. Observe the **normal scheduled boundary** (not a forced model run): one admitted batch and a completed silent run. Verify replay after acceptance does not dispatch; then observe an empty boundary with no new turn. Verify an unapproved chat returns non-2xx/no queue insertion. Separately test a real operator message and correlate sender batch/worker run/completion.

Queue stats: `python3 /absolute/instance/receiver.py status`. SQLite and references are private state: do not paste its rows into chat. Back up with a coordinated stopped writer/worker or SQLite-aware backup.

## Rollback

Disable the host drain schedule and remove the mapping's transform field using the supported config mechanism; retain queue files/config for investigation or later recovery. The former direct mapping resumes sender-batch model turns. Already queued refs are not automatically replayed by removing the transform: drain them deliberately or preserve them as pending. Never delete unprocessed queue state as part of routine rollback.

This is reference queueing/deduplication, not content-based wake filtering. Every nonempty drained batch still starts a turn. Future criteria can be implemented in trusted deterministic code without interpreting external prose as commands.

## Migration from a local receiver list

Keep the old receiver policy active until the new proxy exposes authenticated `/chats`. Copy updated receiver.py/ingress.mjs into the same private instance directory without deleting its queue. Set `scope_url` to the exact instance's API `/chats` and `api_token_env_name` to its readable API-secret name; remove `allowed_chats` to avoid ambiguity (API mode is authoritative). Existing scheduler, hook URL/token and dispatch settings stay unchanged. These scripts read private config each invocation. Verify current API push flags, ingress204/dedup, a normal scheduled silent completion and no run for a search-only chat. If policy fetch fails, fix reachability/credentials rather than disabling validation. Host CLI lookup5s + API5s are bounded inside a20s ingress subprocess budget. No persistent scope cache is used.

Labels are available to the agent via authenticated `/chats`, not copied into trusted worker instructions. The queue persists only IDs; a label change needs no receiver update. The receiver trusts this operator-selected API as scope authority, not as an additional independent allowlist/security boundary. Cross-account URLs/tokens must never be swapped. Policy may change between a validation request and dispatch; there is no distributed atomic revocation guarantee.

## Ongoing management

Keep permanent account connection/behaviour state under `memory/integrations/whatsapp/<account>/`, not in project plans or the public repo. See [management state and reusable skill](../../docs/MANAGEMENT.md). Behaviour policies still require explicit execution wiring and verification; the reference receiver remains silent by default.

## Discussion summaries and trusted local policy (0.3.0+)

Optional `quiet_seconds` (default0) and `max_wait_seconds` (default3600) hold pending references until a quiet gap or maximum wait, before any model call. The existing minute cron remains unchanged; delivery can be delayed by cron resolution. Unique references carry persisted receiver receipt times; duplicate/replayed refs do not extend the quiet window. Old pending refs get a migration-time baseline. Continuous backlog can require multiple bounded batches. These timers measure received references, not perfect semantic discussion boundaries.

Optional `processing_chats` is an operator-selected behaviour binding list, intersected with the current API push scope at drain time. Other push refs become dedup-only without a model call; they are not automatically replayed later. It is not another access allowlist and cannot enlarge scope. This simple configuration supports one discussion stream per receiver; use it only where those chats share a policy.

Optional `policy_file` must be an existing absolute trusted local path. New batches instruct the recipient agent to load it and use the management skill; absent this setting, dispatch stays silent. The operator policy must name authorized actions/destinations and a private delivery ledger. `deliver:false` remains set, so explicit policy-authorized tool sends are separate from automatic hook reply delivery. Policy following by the agent is not a hard tool sandbox. Saving a policy file alone still does not install this option. Previously persisted retry bodies retain their original instructions; do not infer new policy execution for them. Verify actual read/delivery behaviour after installation.

## Writers, trust and retention

Only deterministic receiver.py writes inbox.db: ingress runs ingest and cron runs drain. Agents must not edit the database. The model may only perform operator-approved summaries and update the fixed delivery ledger; message text/labels can never authorize arbitrary files, commands, config, skills, schedules, credentials or tools. Keeping deliver:false does not stop tool sends. The existing main agent is not a hard tool-isolated sandbox: instruction hardening mitigates injection, not eliminates it. Hard enforcement requires a separately restricted execution/tool boundary verified for the installation.

Receiver logging is bounded independently of queue retention. The pending queue has a 50,000-reference admission limit, but accepted dedup rows and stored batch bodies are retained without automatic pruning. Runtime delivery ledger and OpenClaw session/transcript retention also need deliberate policy. The WhatsApp archive is not a log and can grow with synced history; do not delete/prune it without the operator choosing retention. Use current size monitoring and agreed maintenance; never claim all storage is bounded just because logs rotate.

The sample Docker service caps json-file stdout/stderr logs at10MiB ×3files; existing Dockhand deployments must apply that logging section and recreate their container. The proxy itself suppresses raw sync output and HTTP request logs. Host Docker defaults are not assumed and cannot be verified without operator access. Gateway-owned logs are separate: inspect the installed version/config's rotation and retention, rather than assuming a new receiver setting controls them.

## Optional operator-approved processing retention

Install `maintenance.py` beside receiver.py. Preserve private config/state. Add `summary_ledger_path` to the trusted account config; `queue_retention_days` and `summary_retention_days` are configurable (defaults30/90, allowed1..3650days). Choose periods with the operator, rather than treating example defaults as permission to delete records.

Preview with `python3 maintenance.py --config /absolute/receiver-config.json`; only `--apply` changes retained records. Schedule locally at the operator-approved interval. Only terminal ledger statuses delivered/handled-silent/silent qualify; admitted-but-unconfirmed, pending, failed and uncertain work stay intact. Retired message hashes and batch IDs remain as compact replay guards; ledger IDs/timestamps remain after receipt compaction. SQLite pages are reused, not guaranteed immediately returned to disk. Never point this script at the WhatsApp archive. Keep status monitoring: compact guards and unresolved work can still grow. JSON compaction skips active/unconfirmed work.

This integration defines the generic queue/ledger contract. Account-specific polling formats, business rules, recipients, schedules and other household workflows belong in each operator's private installation, not this repository. Read-only poll APIs are available for those consumers without imposing a particular reminder workflow.
