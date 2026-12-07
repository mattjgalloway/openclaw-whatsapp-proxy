# Security and support boundaries

This is an early-stage unofficial integration, not a security audit or official WhatsApp client. The linked device can send; read-only applies to the HTTP interface and fixed CLI commands, not to a compromised container or administrator. All application processes share the archive/session directory.

Keep the API private, use source restrictions and transport encryption where needed, protect account/session/token data and backups, and treat all incoming message/reference content as untrusted. Scope allowlists restrict exposure, not sync collection. No automatic deletion/retention policy is supplied. Event acceptance is not an agent execution acknowledgement.

Do not post credentials, QR codes, phone numbers or message dumps in public issues. Use GitHub's private vulnerability reporting if the maintainer enables it; otherwise obtain a private reporting channel before sharing sensitive details. For ordinary reproducible bugs, use synthetic data and redact identifiers. No support SLA is promised.
