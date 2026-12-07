# Changelog

## Unreleased

- Add optional timezone-aware daily catchup and fast-window schedules per receiver stream, with cutoff-safe final flushing and retry recovery.

- Add configurable OpenClaw processing streams with independent batching clocks, rate limits, turns and retention ledgers; preserve existing account queues and uncertain retry keys.

## 0.4.3 — 2026-12-07

- Accept legacy numeric-hyphen-numeric group JIDs in chat policies, API reads and OpenClaw receiver scope/processing validation.

## 0.4.2 — 2026-12-07

- Add configurable, ledger-confirmed OpenClaw processing retention with compact replay protection.
- Keep household-specific poll workflows outside the reusable integration.
- Do not start the optional bridge for empty/search-only policies; unused push configuration no longer requires a hook credential.

## 0.4.1 — 2026-12-07

- Restore the database context-manager import removed during 0.4.0 preparation; 0.4.0 failed CI and did not publish an image.

## 0.4.0 — 2026-12-07

- Authenticated chat-scoped attachment downloads, bounded temporary storage/concurrency, read-only media access and safe agent-consumer guidance.

## 0.3.0 — 2026-12-07

- Cap Docker logs and rotate receiver logs internally; document remaining state/archive retention boundaries.
- Strengthen untrusted-content instructions against administrative/configuration/file changes, with explicit hard-isolation limitations.

- Optional receiver discussion quiet/max-wait batching and trusted policy-file dispatch, with behaviour-bound chat selection.

- Authenticated, chat-scoped read-only poll listing/results API; local vote coverage is explicitly best-effort.

## 0.2.1 — 2026-12-07

- Require YAML as the sole chat policy; remove environment chat-list and receiver manual-list fallback. Compose now requires the read-only policy bind; create chats.yaml before deploying.

## 0.2.0 — 2026-12-07

- Optional receiver API-policy mode follows proxy push settings without a duplicate allowlist; pending references are revalidated before dispatch.


- Optional authoritative YAML chat policy with comments, labels and default-off per-chat push; existing environment scope remains supported.
- Authenticated `/chats` returns configured policy only, including display labels, without unrestricted archive discovery.

## 0.1.1 — 2026-12-07

- Optional Gateway-host durable receiver queue: model-free ingress, reference deduplication and 60-second scheduled dispatch.
- Readable local chat discovery with name/JID search, configurable limit and optional JSON output.

- Allow PUSH_INTERVAL_SECONDS from 1 to 86400 seconds while retaining the 60-second default.

- Publish a moving `latest` image alias alongside tested stable version tags; deployment example remains version-pinned.

## 0.1.0 — 2026-12-07

- Single-container wacli sync and authenticated read-only HTTP API.
- Exact chat exposure allowlist, independent push scope and configurable batching.
- Durable event-reference deduplication and change-journal reconciliation.
- Optional HTTPS silent OpenClaw hook forwarding.
- Content-free structured lifecycle, reconciliation and batch/hook logs.
- Synthetic tests, Docker smoke test, setup/agent guidance and versioned GHCR release workflow.

Publication is verified by the version-tag workflow and registry, not this changelog alone.
