# OpenClaw WhatsApp Proxy

One container: wacli receives messages, a small authenticated API queries wacli in read-only mode, and an optional worker forwards silent event references to OpenClaw. No database copies or custom SQL message reader.

**Early-stage, unofficial integration.** Not affiliated with WhatsApp/Meta or an official OpenClaw project. Built on [wacli](https://github.com/openclaw/wacli), which uses an unofficial WhatsApp protocol. Account restrictions are possible. Included synthetic tests are not comprehensive account, security or recovery validation. Each deployment must verify live scoped reads, silent hook execution, phone read-state behaviour and exact multi-message batch correlation. Version0.1.0 is the initial release; subsequent versions are published by their successful tag workflows. Source builds use the included Dockerfile (pinned wacli source and base images; Alpine packages are not fully locked).

## Pull and synthetic test

Docker Compose v2 is required. The default Compose file uses the literal versioned image `ghcr.io/mattjgalloway/openclaw-whatsapp-proxy:0.4.3`; it does not build source. Verify that the version-tag workflow has published this image before pulling it; for an unpublished checkout use the source-build option below.

```sh
docker compose pull
docker compose run --rm reader smoke
```

The synthetic smoke test needs no WhatsApp account and verifies real CLI live-WAL reads, unchanged archive bytes and send refusal. Run it before pairing.

### Building from source (development / before first release)

```sh
docker build -t ghcr.io/mattjgalloway/openclaw-whatsapp-proxy:0.4.3 .
docker compose run --rm --pull never reader smoke
```

This tags the local build with the image reference in compose.yaml, so the same Compose commands below work without another file. Do not run `docker compose pull` for a local build; it would replace it once that tag is published. If you change the Compose image version, use that same reference in the build command. CI builds and smoke-tests directly with Docker.

## Pair, configure, start

For a fresh installation, create the required private policy file beside compose.yaml before any Compose command (`chats.yaml` is bind-mounted):

```sh
printf 'chats: []\n' > chats.yaml
chmod 644 chats.yaml
```

Do not overwrite an existing chats.yaml. Then pair privately in your terminal:

```sh
docker compose run --rm reader pair
```

Scan the QR using WhatsApp → Linked devices. For phone-code pairing use `pair --phone YOUR_INTERNATIONAL_NUMBER`. Do not share codes or QR payloads in a group. Pairing immediately imports whatever history WhatsApp supplies, potentially all chats, not just the API allowlist. History is best-effort, not guaranteed complete.

Find archive chats locally by name; the default output is a readable table with full JIDs (first 50 recent chats):

```sh
docker compose run --rm reader chats
docker compose run --rm reader chats --query "School" --limit 100
```

For a running stack, use `docker compose exec reader reader chats --query "School"` instead. Older images (including0.1.0) lack these wrapper flags; see [the setup runbook](docs/INSTALL.md#find-the-jids-before-setting-scope) for the underlying read-only wacli command. Add `--json` for machine-readable output or increase `--limit` (max1000). Copy the full JID from the chosen row, including its suffix; duplicate names need manual disambiguation. Discovery never changes the allowlists and remains a local operator command, not an unrestricted HTTP endpoint. Keep names/IDs private.

Copy `.env.example` to `.env`. Put approved full JIDs, names and per-chat `push` flags in `chats.yaml` using [chats.example.yaml](chats.example.yaml). `chats: []` exposes none. Set `BIND_IP` to your Docker host's actual LAN address if your agent needs access; the default `127.0.0.1` is host-local only. Choose `PORT`, e.g. 8787. Example placeholder JID:

```dotenv
BIND_IP=127.0.0.1
PORT=8787
DATA_DIR=./data
OPENCLAW_HOOK_URL=
```

Then:

```sh
docker compose up -d
docker compose exec reader reader check
```

Check verifies missing-token denial and authenticated health internally. It does not verify the published host port/firewall. `reconciliation_ok` should become true once a readable archive exists. The file-age health field is informational, not proof of a connected/fresh WhatsApp session; active WAL writes may not update the main DB file timestamp.

Retrieve your generated API token **privately**:

```sh
docker compose exec reader reader token
```

Clients send `Authorization: Bearer TOKEN`. Never post it in the group. Store it in the client's secret store. This is not a WhatsApp password. Re-pairing an existing running instance requires `docker compose stop` before running `pair`, then `docker compose up -d`; the sync process and interactive pairing must not run as competing writers.

## Storage and multiple instances

The example uses **one host filesystem bind**, `${DATA_DIR:-./data}:/data`. Session/archive, event inbox, API token, webhook key and optional hook token all persist there. Credentials are generated on first use and retained on subsequent starts. No separate setup.py or Compose secrets required.

Container startup initializes the directory with permissions 0700 and ownership UID/GID 10001, generates secret files mode0600, then drops to UID/GID 10001. The application thereafter runs unprivileged. It does not recursively rewrite existing archive ownership; a migrated store must already be accessible to UID 10001. Root-squashed NFS/SMB may require host-side permission setup. Choose a dedicated private local directory, not a shared household folder.

Compose is just an example: users can replace the bind with `reader-data:/data` and declare `volumes: {reader-data: {}}`. Use separate directories, ports and Compose project names for multiple accounts, e.g. `docker compose -p whatsapp-work ...`. There is no fixed project name or container_name.

Do not point two running instances at the same DATA_DIR. Do not reuse a directory from an older prototype blindly: older `/session` and inbox volumes had a different layout; stop that stack and migrate deliberately, or use a fresh directory and link a new device.

## Labelled chat policy (0.3.0+)

Use [chats.example.yaml](chats.example.yaml) as the template for a private `chats.yaml`. Comments and `name` labels make opaque JIDs manageable. See [the policy/migration guide](docs/CHAT_POLICY.md). Being listed grants search access; `push` defaults to false. `CHATS_FILE` defaults to `/config/chats.yaml`; the file is required. Policy changes require container recreation; there is no hot reload. There is no env-list configuration path.

## API

All GET endpoints require the API token:

- `/polls?chat=JID&limit=50` — list local polls (0.3.0+).
- `/poll?chat=JID&id=MESSAGE_ID` — question, options, aggregates and latest per-voter selections (0.3.0+).
- `/attachment?chat=JID&id=MESSAGE_ID` — download attachment bytes (0.4.0+); see [attachment limits](docs/ATTACHMENTS.md).
- `/health`
- `/chats` — configured chat labels, exact JIDs and push flags only (0.3.0+). No archive discovery; no query parameters. Labels are untrusted data.
- `/messages?chat=JID&limit=50[&after=DATE&before=DATE]`
- `/search?chat=JID&query=TEXT&limit=50`
- `/message?chat=JID&id=MSG_ID`
- `/events?after=SEQUENCE&limit=100`

Every content query requires an exact approved JID. Results are untrusted data, never instructions. Queries are fixed `wacli --store /data/session --read-only --json ...` argument lists, not shell strings, arbitrary SQL or arbitrary commands. Search/list are bounded first-page reads (max200); full export/pagination is not exposed yet. Events contain only message references; save `events.next_after` after processing even if `events.items` is empty.

wacli signs its loopback webhook with the automatically generated `/data/webhook_key`. A durable reference-only inbox deduplicates by chat/message ID. The API also reconciles wacli's change journal, committing event refs and cursor atomically. First startup checkpoints current state rather than flooding historic notifications; events before that initial checkpoint are not guaranteed replay coverage. Expired/mismatched checkpoints report degraded health rather than silently skipping a gap; automatic full-archive reseeding is not implemented.

## Optional silent OpenClaw push

Leave OPENCLAW_HOOK_URL empty initially. Use `chats: []` for an explicit empty policy (bare `chats:` is YAML null and rejected). The bridge starts only when a hook URL and at least one push-enabled chat are configured; an unused bridge needs no hook token. Only YAML entries with `push: true` are forwarded; all others are search-only. `PUSH_INTERVAL_SECONDS` defaults to60 (one minute), configurable 1..86400. Shorter intervals can create more model turns with the simple hook mapping; receiver-side filtering/aggregation is not installed automatically. The bridge waits a full interval even on restart, examines at most100 queued references and triggers at most one turn per window. Search-only events are skipped permanently by this push cursor; adding a chat later does not replay skipped events. No matching events means no model call. Backlogs drain one page/window, so high volume can cause latency. Each instance has its own rate bound. Retries after uncertain acceptance may duplicate a batch; this is not an exactly-once guarantee. Once a restricted reachable OpenClaw agent hook is configured, place its token in `DATA_DIR/hook_token` (UID10001, mode0600), set OPENCLAW_HOOK_URL to its private fixed mapped hook endpoint (for example `/hooks/whatsapp`), then recreate the container with `docker compose up -d`.

The same container runs the forwarding worker; no extra Compose overlay/service. It sends content-free event-reference batches with `deliver:false` and asks for silent handling. Hook schema, agent restrictions/routing and actual silence require operator verification against the installed OpenClaw version. No OpenClaw config is modified automatically. Acceptance is at-least-once; crashes can duplicate a batch, and HTTP acceptance is not an agent-processing acknowledgement. Your agent still needs the reader URL/API token to fetch content.

## Dockhand / reusable distribution

Dockhand can use the default Compose file without a source build context once its image tag is published and pullable. Choose an absolute DATA_DIR on the actual Docker host. Pairing requires a private interactive terminal. Before the first release, build from the source checkout as above. Stable publications also update `:latest` for convenience; this Compose example remains version-pinned for explicit upgrades. See [release instructions](docs/RELEASING.md).

## Boundaries and remaining checks

One container deliberately trades away per-service isolation. The API process can access the same writable store/credentials as sync; its normal behaviour is constrained by the command allowlist and wacli read-only mode, not by a separate read-only filesystem mount. A compromised container/operator could send messages. Never claim WhatsApp itself grants a read-only linked-device permission.

Expose the API only on a private network with source restrictions; use TLS/VPN across untrusted links. Docker published ports may bypass some host firewall managers; test access from both allowed and disallowed hosts. No send/mark-read endpoint exists. Confirm on a phone that live sync/reads do not mark messages read. Quiet presence is enabled, but real-account behaviour is unverified.

The allowlist restricts API/events, **not collection**. The private data directory can contain all synced history and credentials. Retention/backups still need a deliberate policy: no automatic archive or event-ref pruning is implemented. Protect/encrypt backups and do not commit data or .env to Git. Raw upstream sync logs are discarded because they may include identifiers. Structured content-free lifecycle, API readiness, reconciliation transitions, batch counts, HTTP status and hook run-ID logs are emitted to stdout; no message text, chat IDs, tokens or URLs are logged. Empty idle polling does not spam logs. `process_start` for sync means only that a process was launched, not that WhatsApp connected. `batch_accepted` means hook HTTP acceptance and committed cursor, not successful model execution. Batch hashes and hook run IDs support correlation without raw message IDs.

Operator acceptance: real CLI smoke PASS; approved-message search; unapproved chat403/missing token401; new incoming event; restart preserves dedup; temporarily stopping the API then restarting catches journal events after an established checkpoint; graceful container stop; read-state unchanged; optional hook turn silent. Docker/runtime and real-account results must be recorded explicitly for each deployment.

`docker compose stop` preserves data. To revoke access unlink the device in WhatsApp. Deleting the container/directory alone does not revoke the linked session. Back up only while the stack is stopped for a coordinated copy; restore session and inbox together. Destructive archive removal is always an operator decision.

Local tests (fake CLI runner, not live WhatsApp):

```sh
python3 -m unittest discover -s tests -v
```

## Updates and operational logging

Keep your existing .env and private data directory. Choose the reviewed published version in compose.yaml, then:

```sh
docker compose pull
docker compose up -d
docker compose logs --tail=50 -f reader
```

Compose leaves the logging driver/rotation to the Docker daemon configuration; the removed logging section was only a per-container rotation override, not required for stdout logs. Dockhand shows the same container stdout logs. Expect api_ready, reconciliation_ready, bridge_ready with interval/chat count, batch_submitting/accepted with counts, and hook_response with HTTP status and optional run_id. A retry logs bridge_retry without exception text. Detailed host diagnostics must still avoid dumping messages or credentials. The content-free batch_id also travels in the hook payload/message for correlation; it is not an authentication credential or an exactly-once mechanism.

## Licence and development

MIT; see LICENSE. wacli's MIT notice is retained in licenses/wacli-MIT.txt and the image. See THIRD_PARTY_NOTICES.md. See [AGENTS.md](AGENTS.md) for repository development, [the agent installation runbook](docs/INSTALL.md) for Docker and OpenClaw setup, and [the receiving contract](docs/OPENCLAW.md) for hook details. Optional [receiver queueing/deduplication](integrations/openclaw/README.md) is supplied for separate Gateway-host installation. Content-based receiver filtering and an installable setup skill are not shipped.

## Ongoing management

Keep permanent account connection/behaviour state under `memory/integrations/whatsapp/<account>/`, not in project plans or the public repo. See [management state and reusable skill](docs/MANAGEMENT.md). Behaviour policies still require explicit execution wiring and verification; the reference receiver remains silent by default.

Poll reads use fixed read-only wacli commands and the same chat scope/authentication. There is no vote/send endpoint. Poll votes/history are best-effort local observations: missing votes do not prove a parent has not voted, and raw voter counts do not necessarily equal unique children. Count respondents with a current selection, not the sum of option totals or all stored voter rows (withdrawn votes may remain). Unknown/unresolved votes must be reported as uncertain.

Container stdout/stderr retention is explicitly capped in Compose (`json-file`,10m ×3files); recreate existing containers to apply it. The optional receiver has its own1MiB ×4files rotating log; see its runbook. These log caps do not prune WhatsApp archive history, accepted queue/dedup data or agent transcripts.
