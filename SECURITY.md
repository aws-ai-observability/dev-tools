# Security Policy

## Supported versions
Security fixes go to the latest minor release.

## Reporting a vulnerability
Do not open a public issue. Use GitHub's private vulnerability reporting
("Security" → "Report a vulnerability") on this repository. Expect
acknowledgement within 5 business days.

## Scope of particular concern
- Sensitive content (prompts, completions, tool arguments, credentials) leaking past redaction to an exporter.
- Diagnostics (`doctor`) output exposing secrets.
- Any code path that modifies AWS resources or IAM. The toolkit is read-only by design.
