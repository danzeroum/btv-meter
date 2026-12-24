# AGENTS.md

Rules for agents working in this repository. The normative source is `spec/BTV-METER-STD-001.md`.

## MUST

- Use `pydantic>=2,<3` as the only runtime dependency. `pytest`, `ruff` and `jsonschema` live only in the `dev` extra.
- Keep the engine pure and deterministic. It never opens a database or network connection and never stores counters.
- Use `int` for every quantity, quota, threshold, `cost_micros` (1,000,000 micros = 1 currency unit) and `latency_ms`. Reject `float`, `NaN` and `Inf`. Keep `bool` distinct from `int`.
- Keep the invariant `0 < warn_threshold < throttle_threshold <= hard_limit` and `projected_usage == current_usage + requested_units`.
- Fail closed: a metric missing from the policy is an error, never `allow`.
- Deduplicate by `(tenant_ref, metric_name, idempotency_key)`; the first event wins and ignored duplicates are counted.
- Align windows in UTC only and keep rollups ordered by `(tenant_ref, metric_name, window_start)`.
- Serialize canonically: recursively sorted keys, Unicode NFC, compact separators, UTF-8.
- Keep decisions Zero-PII: only opaque references and integer counters.
- Keep `ledger_target` as `{ "source_pillar": "host", "actor_kind": "system", "subsystem": "btv-meter" }`. Keep `metadata` at 31 scalar keys or fewer and never use the key `subsystem`.
- Create every `argparse.ArgumentParser`, including subparsers, with `allow_abbrev=False`. CLI errors never echo input values.
- Keep the standard, the schemas and the models in strict parity: a change to one is a change to the others in the same pull request.
- Write all files in English, concise, with no placeholders.
- State only technical verification claims for the inspected scope, and declare what is out of scope.

## MUST NOT

- Import code from `btv_data`, `btv_ledger`, `btv_hitl`, `btv_retention`, `btv_redact`, `btv_qr`, `btv_sync`, `btv_guard`, `btv_rls_kit` or any other pillar. Interoperate only through JSON contracts.
- Use PostgreSQL or Docker in this repository.
- Include real personal data, real client or tenant names, hostnames, IP addresses or credentials.
- Claim payment, billing, financial, tax or any other certification.
- Commit `build/`, `dist/`, `.venv/`, `.pytest_cache/`, `.ruff_cache/`, `__pycache__/` or `*.egg-info`.
- Change repository visibility or touch other repositories.
