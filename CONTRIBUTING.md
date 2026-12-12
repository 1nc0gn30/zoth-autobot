# Contributing to Zoth AutoBot

Contributions, bug reports, and security reviews are welcome.

## Design Invariants
1. **Zero Runtime Dependencies:** Core Python modules (`*.py`) and browser code (`public/*.js`) must rely strictly on the Python 3.10+ standard library and vanilla browser APIs.
2. **Local-First, Zero Cloud Egress:** All outbound HTTP calls (webhooks, peers, bridges) must pass through `notify.resolve_sovereign_ip()` + `notify.build_pinned_opener()` (loopback, RFC-1918 LAN, or Tailscale only).
3. **100% Free & Open-Access:** No paywalls, blur locks, or gated features.
4. **Deterministic Equilibrium Proofs:** Any change to scoring or hysteresis in `governor.py` must keep the 9-scenario calibration proof suite at `9/9 (100%)` with `0%` FP / `0%` FN.

## Local Verification Gate

Run these checks before opening a pull request:

```bash
# 1. Byte-compile, lint & strict Bandit security scan (0 warnings, 0 Medium/High)
python3 -m py_compile *.py tests/*.py
flake8 --select=E9,F63,F7,F82,F401,F841,F811 *.py tests/*.py
bandit -ll *.py

# 2. Full Python test suite with coverage across all 12 modules
pytest -v --cov=bridge --cov=cli --cov=context_monitor --cov=diagnostics \
  --cov=git_enricher --cov=governor --cov=lifecycle --cov=mcp_server \
  --cov=notify --cov=peers --cov=server --cov=synthesizer tests/

# 3. Shared browser engine syntax & Node.js unit tests
node --check public/autobot_engine.js
node --check public/app.js
node --test tests/test_frontend_engine.mjs
```

See [SECURITY.md](SECURITY.md) for threat model details and responsible disclosure.
