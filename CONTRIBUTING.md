# Contributing to BSD Lab

BSD Lab welcomes mathematical, Lean, retrieval, verification, security, documentation and
computing contributions. The project investigates BSD; it does not claim to have solved it.

## Ground rules

- Start from an approved, versioned objective. Do not weaken a statement or change its identity.
- Do not submit `sorry`, `admit`, new axioms, unsafe code, metaprograms or unrestricted imports.
- Treat AI output as an untrusted proposal. Lean success and the declaration-specific axiom audit
  are required, but they are not a substitute for mathematical review.
- Keep benchmarks, demonstrations, candidate formalizations and reviewed scientific results
  clearly separated.
- Never commit local databases, generated catalogs, model logs, credentials, personal paths or
  private research data.
- Do not run overlapping research writers. One worker is the default.

## Contributor setup

Requirements are a pinned Lean toolchain, Python 3 and Git. Ollama is optional and is used only for
approved local experiments. Dependency downloads require network access and are never performed by
the public website.

```bash
git clone https://github.com/AhyanInABucket/BSDLAB.git
cd BSDLAB
lake exe cache get
lake build
python3 -B -m unittest discover -s engine/tests -v
python3 scripts/clay_refs.py verify
```

Preview the static website locally:

```bash
python3 -m http.server 8000 --bind 127.0.0.1 --directory docs
```

The server must remain loopback-only. Do not expose Ollama, SQLite files or research execution over
the network.

## Mathematical contribution workflow

1. Open a research-objective issue using `.github/ISSUE_TEMPLATE/research-objective.yml`.
2. Record the exact task ID, version, statement hash, imports and mathematical dependencies.
3. Submit a structured proof plan containing only reviewed operation and premise identifiers.
4. Run the relevant Lean theorem and `#print axioms` in the pinned environment.
5. Include exact commands, source hashes, environment fingerprints and failures.
6. Request mathematical review. A passing artifact is not automatically a novel result.

`examples/contributions/sri-005-multistep.example.json` shows the offline schema. Validate such data
with `engine/contributions.py` through a developer-authored caller that supplies the approved task
context. Validation parses data only: it does not execute the contribution or trust its claimed
verification status.

## Pull requests

- Keep changes small and focused.
- Add positive and negative tests for verification or security behavior.
- State whether Lean was run, list the exact Python test command and report failures honestly.
- Preserve the 42-event historical ledger and the original BSD target.
- Do not include generated experiments, `.bsd-lab/`, `docs/research.json` changes, caches or backups.

The pull-request template records the required evidence. Project maintainers decide whether an
approved artifact is rechecked and promoted through the trusted research process.
