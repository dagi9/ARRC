# Security Policy

## Supported versions

ARRC 2.2 is a research-grade multi-agent execution framework. Security updates
are provided on a best-effort basis. There are no versioned release branches;
the `main` branch receives fixes.

| Version | Supported |
|---------|-----------|
| main    | ✅        |

## Reporting a vulnerability

Security vulnerabilities should be reported privately, **not** as public GitHub
issues.

Please report security vulnerabilities privately using the repository's
security advisory mechanism (GitHub "Report a vulnerability" or a private
security advisory), **not** as public GitHub issues. Include a description
of the issue, steps to reproduce, and any suggested remediation. Do not
include API keys, credentials, or other secrets in your report.

We will acknowledge receipt of your report and work with you to understand
and address the issue.

## Security practices in ARRC

### Secrets management

- Never commit `.env`, `secrets.env`, `api`, `api 2`, or any file containing
  API keys, provider credentials, or private keys.
- Copy `config/env.example` to `.env` locally and fill in your own values.
- The `start_arrc.sh` script loads optional credentials from
  `${HOME}/.config/arrc/secrets.env` (outside the repository).
- API keys and credentials are never logged or written to artifacts.

### Inference security

- All inference routes through `GatewayClient` → LiteLLM → provider.
- Agents never call providers directly.
- Model qualification and free-inference eligibility are enforced before
  routing.
- Strict $0 inference policy: no paid inference, no automatic paid fallback,
  no auto-recharge.

### Tool execution security

- Tool invocation is mediated by ModularMCP with server-side permission
  enforcement (`is_tool_allowed`).
- Bash execution is sandboxed to the workspace directory (no path escape).
- No unrestricted shell access.

### Data storage

- SQLite (`arrc.db`) is the durable source of truth and may contain operational
  data. Do not publish database files.
- Redis is a fast coordination cache; not the source of truth.
- Artifacts are stored on disk with integrity hashes recorded in SQLite.

## Vulnerability disclosure

We follow coordinated disclosure practices. Reports will be acknowledged
within a reasonable timeframe, and fixes will be applied to `main` as soon as
practical.
