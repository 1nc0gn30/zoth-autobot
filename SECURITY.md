# Security Policy — Zoth AutoBot (`zoth-autobot`)

## Threat Model & Architectural Boundaries

Zoth AutoBot is designed as a **local-first, zero-egress governor daemon** (`127.0.0.1:8192`) that inspects local AI agent transcripts (Antigravity, Hermes SQLite, Meta Muse Code) and synthesizes specialist bot blueprints.

### Enforced Controls

1. **Strict Loopback Binding & CORS/CSRF Defense (`server.py`)**:
   - Binds to `127.0.0.1:8192` by default.
   - `is_allowed_origin()` parses origins with `urllib.parse.urlparse()` and permits only `http(s)://127.0.0.1`, `http(s)://localhost`, or exact `https://*.ts.net` Tailscale hostnames (rejecting spoofs like `*.ts.net.attacker.com`, `127.0.0.1.evil.com`, `javascript://`, and `null`), returning `Vary: Origin`.
   - All `POST` endpoints require `Content-Type: application/json` (`415` otherwise) and reject `Sec-Fetch-Site: cross-site` or disallowed `Origin` headers (`403`).
   - Request bodies are strictly bounded (`MAX_JSON_BODY_BYTES`), malformed JSON returns `400`, NUL bytes (raw and percent-encoded `%00`) return `400`, and static file serving enforces resolved-path containment inside `public/`.
   - Local loopback framing uses `Content-Security-Policy: frame-ancestors 'self' http://127.0.0.1:3000 http://localhost:3000`; public Netlify deploys enforce `X-Frame-Options: SAMEORIGIN`.

2. **Prompt-Injection Fencing & Secret Redaction (`synthesizer.py`, `server.py`)**:
   - All untrusted session excerpts (pitfalls, user prompt snippets, git commit messages) pass through `sanitize_prompt_fragment()`, which strips ANSI/control characters and triple-backtick fences, neutralizes prompt-override directives, and redacts API keys (`sk-`, `ghp_`, `gho_`, `AKIA`, `Bearer`, URL credentials, PEM headers).
   - Untrusted session telemetry is fenced outside `Operating invariants:` under an explicit non-authoritative heading.
   - Markdown blueprint exports escape nested triple backticks (`'''`) and CSV ledger exports neutralize spreadsheet formula prefixes (`=`, `+`, `-`, `@`, `\t`, `\r`).

3. **Workspace Confinement & Safe Git Execution (`git_enricher.py`, `context_monitor.py`)**:
   - `enrich_workspace()` confines git and manifest reads to resolved paths inside `WORKSPACE_ROOT` (`~/NullAITech`, plus optional `ZOTH_AUTOBOT_EXTRA_WORKSPACE_ROOTS`). Synthetic snapshots (`source_path == "synthetic"`) never trigger local filesystem/git probing.
   - Git subprocesses execute with `stdin=DEVNULL`, `GIT_TERMINAL_PROMPT=0`, `-c core.fsmonitor=false`, `-c core.hooksPath=/dev/null`, and strict `1.2s` timeouts.
   - Hermes SQLite (`~/.hermes/state.db`) is opened strictly in read-only URI mode (`mode=ro`, `PRAGMA query_only=ON`, `PRAGMA busy_timeout=2000`).

4. **Atomic State Persistence & Bridge Safety (`bridge.py`)**:
   - State and audit ledger writes serialize via cross-process `fcntl.flock` (`data/.state.lock`) with `fsync()` and atomic replace.
   - Outbound HTTP bridge calls validate `http`/`https` URL schemes only (blocking `file://` SSRF) and cap response sizes at 1 MiB.
   - Duplicate bot consolidation migrates full remote memories and gates remote `DELETE` strictly on survivor sync success.

## Reporting a Vulnerability

If you discover a security issue in `zoth-autobot`, open a private security advisory on GitHub (`1nc0gn30/zoth-autobot`) or contact Neal Frazier Tech directly via [nullai.tech](https://nullai.tech).
