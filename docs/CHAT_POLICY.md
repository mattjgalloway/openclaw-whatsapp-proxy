# Labelled chat policy and migration

**Requires 0.2.0 or newer; not supported by 0.1.1. Verify image publication before activating.** Keep the running env configuration until then. No live deployment is modified by installing repository files.

**Unreleased simplification:** YAML is now required in source; env-only configuration is removed. Tagged 0.2.0 still supports the older optional-file path. Deploy the next verified image to use the YAML-only behaviour.

## One source of truth

Copy `chats.example.yaml` to a private `chats.yaml` next to your deployment Compose file, not to the public repository. Example (synthetic identifiers):

```yaml
chats:
  # Community announcements: use the announcement subgroup JID.
  - name: Example school announcements
    jid: "120363000000001@g.us"
    push: true
  - name: Example football parents
    jid: "120363000000002@g.us"
    push: false
```

Every entry is searchable; omitted `push` is false. `name` is optional display metadata (at most 200 characters), not an access-control identifier or instruction. Full exact JIDs and explicit YAML booleans are required. Unknown fields, duplicate JIDs/keys, YAML aliases, missing files and malformed policy fail closed. Use `chats: []` to expose nothing. YAML is the only source. CHATS_FILE defaults to /config/chats.yaml; missing/blank/invalid files fail closed. Environment chat lists are not read.

## Docker / Dockhand

1. Put approved JIDs and push selections into the private file. Verify against the old lists; names do not grant access to similarly named chats. A community parent does not include its subgroups.
2. Use an absolute host path to this file in Dockhand, readable by container UID10001. Add a read-only volume alongside the existing data bind:

   ```yaml
   volumes:
     - '${DATA_DIR:-./data}:/data'
     - '/absolute/private/deployment/chats.yaml:/config/chats.yaml:ro'
   environment:
     CHATS_FILE: /config/chats.yaml
   ```

   This is a fragment: preserve the rest of the existing service/environment. Create the file before deploying; do not let a missing bind source become a directory.
3. Select the verified new image, deploy/recreate and run `reader check`. Confirm expected count, authenticated `/chats` and a scoped search. Remove old env scope lists; the current source no longer reads them. Preserve data, credentials and other settings.
4. After editing the file, **recreate** the container (`docker compose up -d --force-recreate reader`, or Dockhand's equivalent). API and bridge read policy at startup. A simple process restart can retain an old file bind after an editor's atomic replacement. No hot-reload claim.

Rollback to 0.1.1 requires restoring env scope lists, because it does not support CHATS_FILE. Do not remove session data or re-pair.

## OpenClaw metadata and push scope

Authenticated `GET /chats` returns `{"untrusted_data":true,"chats":[{"jid":"…@g.us","name":"Example","push":true}]}`. It lists **only operator-configured entries**, not every WhatsApp chat. It takes no query parameters and never calls wacli. The existing API token is required. This does not implement unrestricted chat discovery. An empty YAML chats list returns an empty list.

An agent may look up configured names through this endpoint rather than maintaining a second name map. Treat labels as untrusted display text, just like message content. Do not include them in trusted prompts, shell commands or logs. Comments remain in the file and are not sent through the API.

The optional receiver can use a fixed trusted `scope_url` ending in `/chats` plus its account-specific `api_token_env_name`. It admits only rows whose push flag is true. See [the receiver runbook](../integrations/openclaw/README.md). Incoming hook payloads cannot select the policy URL, token or account. No second hand-maintained push list is needed in this mode. HTTP is appropriate only on the existing private trusted network; use HTTPS/VPN across untrusted links.

Deployment order: publish/deploy new proxy first; verify `/chats`; install the matching receiver scripts; switch its private config from `allowed_chats` to `scope_url`/`api_token_env_name`; test a real pushed message and a search-only exclusion. Until then the old receiver still needs its manual list. Do not point it at 0.1.1's nonexistent endpoint.

Revocations take effect for future ingress and pending dispatch after the proxy is recreated; they cannot undo an already-admitted model run. A policy check and later dispatch are not an atomic distributed transaction. Skipped events are not automatically replayed when push is enabled later.
