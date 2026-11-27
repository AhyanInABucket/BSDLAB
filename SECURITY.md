# BSD Lab security policy

## Scope

BSD Lab processes untrusted model text, retrieval results and external contribution data. The public
website is static and read-only. It must never expose Ollama, research databases, credentials,
private paths or an execution endpoint.

## Current execution boundary

- Models may select only identifiers from a developer-authored proof-plan allowlist.
- Trusted code renders fixed Lean fragments; arbitrary model-generated Lean remains disabled.
- The theorem statement, imports, declaration identity and source hash are checked.
- Lean acceptance requires an exact axiom audit allowing only `propext`, `Classical.choice` and
  `Quot.sound`.
- On the supported Mac, Lean runs fail closed inside a deny-by-default Seatbelt profile with no
  network, restricted reads, dedicated experiment writes, per-attempt RSS/output/time limits and
  process-group cleanup.
- The research session has one worker by default and a total wall-clock budget.

Seatbelt is genuine kernel enforcement, but `sandbox-exec` is deprecated and is not a VM,
container or independent checker. Broader generated code remains out of scope. See
`docs/FUTURE_EXECUTION_ARCHITECTURE.md` for the planned Linux boundary.

## External submissions

Offline contributions are untrusted JSON data. Schema validation does not authorize execution,
verification or database promotion. Maintainers must independently match the objective identity,
reproduce the artifact in a clean pinned environment and review its mathematical meaning.

## Reporting a vulnerability

Do not include secrets, exploit payloads against real systems or private research data in a public
issue. Use GitHub's private vulnerability-reporting feature for this repository when available. If
that feature is unavailable, open a minimal public issue asking a maintainer to enable a private
reporting channel; do not post sensitive details.

No security bounty or response-time guarantee is currently offered.
