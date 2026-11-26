# BSD Lab — project context and development handoff

Last updated: 2026-11-26, after the first two-model benchmark. This is a curated handoff from the project's development conversation, not a transcript. Actual local files and test results supersede this account.

## Mission

Build an open, collaborative AI research laboratory inspired by pequalnp.com/live, targeting the Birch and Swinnerton-Dyer conjecture (BSD). The central rank equality is rank E(Q) = ord_{s=1} L(E,s); the full conjecture includes a leading-coefficient formula. Work toward meaningful formalization and research, not simply high proof counts. Publish transparent verified results, failed attempts, and eventually mathematical dependencies, and attract academic collaborators and compute sponsorship. Reusable architecture for other Millennium Prize Problems is a long-term goal.

## Current state and environment

- User reports successful public GitHub Pages deployment from `main` / `docs`, and local website works. Actual public URL has not been provided in chat. Repository on Mac: `~/Desktop/BSDLAB` (case as shown in VS Code). Upstream: https://github.com/lean-dojo/LeanMillenniumPrizeProblems . Preserve its license and definitions. Target reported in `Problems/BirchSwinnertonDyer/Millennium.lean`: `MillenniumBirchSwinnertonDyer.ClayBirchSwinnertonDyer`; inspect actual formalization and its assumptions rather than presuming completeness.
- macOS Apple M2, 8 CPU cores (4 performance, 4 efficiency), 24 GB unified memory. Two concurrent workers ran successfully according to user, with elevated resource usage; one worker for experiments is prudent. Lean version displayed 4.31.0; Lake and Mathlib installed and built. Python 3, VS Code, Git and local Ollama are operational.
- Installed local models: `qwen2.5-coder:7b`, `qwen2-math:7b-instruct`. Server command used: `OLLAMA_NUM_PARALLEL=2 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_HOST=127.0.0.1:11434 ollama serve`. No external paid inference integration is established.
- Terminals: Ollama server (keep running), Development (Python/Git), Website (`python3 -m http.server 8000 --bind 127.0.0.1 --directory docs`). Website reads periodic JSON snapshots; GitHub Pages does not receive live local changes until publication. No need to expose the local Ollama server.

## Repository inventory (reported or seen in prior code/screenshots)

| Path | Responsibility |
|---|---|
| `Problems/`, `Problems.lean`, `Tests/`, `lakefile.toml`, `lean-toolchain`, `lake-manifest.json` | Upstream Lean formalizations and build setup |
| `BSDLab/Demo.lean` | Two trusted demonstration theorems (rational point and nonzero discriminant), verified locally |
| `BSDLab/*.lean` | Generated attempt files, successful and failed; failed files intentionally may not compile |
| `agents/director.md`, `agents/prover.md`, `agents/critic.md` | Local model role prompts, not Codex's AGENTS.md |
| `engine/verifier.py` | First trusted manual demo verifier; simple JSON logging, not hardened |
| `engine/orchestrator.py` | V0.1 sequential director/prover/critic, structured choices, feedback, persistent task history and bounded cycles |
| `engine/task_library.py` | Developer-authored fixed theorem statements, IDs, programs, per-task allowed tactics |
| `engine/parallel_engine.py` | V0.2 concurrent workers, local Ollama, SQLite event storage and atomic JSON export, bounded workloads |
| `engine/proof_benchmark.py` | V0.3 separate sequential model comparison, fixed theorems and shared vocabulary of 17 trusted tactics; up to three tactics per proposed sequence |
| `.bsd-lab/research.sqlite3` | Local SQLite ledger; merge/dedup old JSON on startup; inspect schema before changes |
| `.bsd-lab/benchmarks/<run>/report.json` | Separate detailed benchmark reports, not public research events |
| `docs/index.html`, `docs/research.json`, `docs/.nojekyll` | Static research site, public event export, GitHub Pages setup |
| `.gitignore` | `.bsd-lab/` added to ignore local DB and benchmark artifacts |

There may be unsaved/uncommitted edits: last screenshot showed an unsaved `orchestrator.py` and multiple modified/untracked files. Save/inspect them before editing; do not overwrite or commit indiscriminately. A previous JSON backup was made on Desktop. Do not assume current branch is clean or all code has been pushed.

## Progress and evidence

1. Forked/cloned upstream, installed Elan/Lean/Lake, cached Mathlib, built upstream.
2. Verified demo Lean file. `#print axioms` showed standard axioms `propext`, `Classical.choice`, `Quot.sound`.
3. Local model initially looped/returned wrong tactic. Introduced response limits and JSON-schema structured outputs, strict integer validation, retries; later scheduler fallback is explicitly logged in V0.2.
4. First successful automated session BSD-001: `simp` failed, Lean feedback returned, `simpa only [neg_sq] using h` passed, critic logged. Critic mistakenly described reflection coordinates; actual theorem proves `(x,-y)` from `(x,y)`. Critic prose is unreliable.
5. Memory skips already passed tasks and previously failed tactics. Expanded initial 2 tasks to 12, then added IDs BSD-101–106 (finite-field affine counts, discriminant nonzero scaling, cubic secant). Exact current task inventory requires reading local file. Verified examples BSD-005 and BSD-007 seen in dashboard; latter uses existing Mathlib `WeierstrassCurve.b_relation`.
6. Website created and user confirmed local and public deployment. Current layout: Overview, Live record, Research, Proofs, About & support. Warm off-white scientific/editorial look, green accent, preserve design.
7. Parallel engine initially found no eligible tasks, then ran after six new tasks were added; user reports successful two-worker run. Do not infer inference concurrency or throughput without measuring. Existing ledger preserved. Current tasks may again be exhausted.
8. Model benchmark screenshot (2026-11-26): `qwen2.5-coder:7b` 3/4 tasks, 7 attempts, 71.67s; `qwen2-math:7b-instruct` 3/4 tasks, 7 attempts, 40.13s. Math model provisional speed preference only; sample tiny, fixed order, cold/warm effects uncontrolled. Math model summary shows 5 Lean runs, 0 model errors. BENCH-03 (scaled point) remained unsolved within budget by Math model in screenshot; inspect report for both models' per-task results. No need to treat failed benchmark as open mathematics. Reports saved locally and public research.json unchanged.

## V0.4 phases 1-2 implemented locally

- Before source changes, a consistent 42-event SQLite backup, public JSON snapshot, benchmark report and SHA-256 manifest for generated Lean artifacts were saved under ignored local storage at `.bsd-lab/backups/v0.4-phase1-20261126/`. The backup passed `PRAGMA integrity_check`.
- All 18 demonstration tasks and all 6 V0.3 benchmark tasks now have explicit version `1` identities and frozen SHA-256 statement hashes. Existing unversioned history is accepted only for the frozen version-1 statement; new events record task version and statement hash.
- `engine/verification.py` is the shared trusted-template verifier for the sequential runner, parallel runner, benchmark runner and manual demo verifier. It validates the fixed declaration, statement hash, trusted imports and one-line allowlisted proof steps; refuses conflicting artifact overwrites; invokes Lean in its own process group with bounded time; redacts local paths; and requires an exact declaration-specific axiom audit allowing only `propext`, `Classical.choice` and `Quot.sound` (or no axioms).
- Verification records now distinguish `lean_error`, `timeout`, missing or ambiguous audits, unauthorized axioms, launch errors and source rejection while retaining the public `passed`/`failed` field. They include declaration, source hash, exact axiom set, Lean return code, verifier version and verification time.
- The sequential-runner syntax error was repaired. The parallel runner now defaults to one worker and derives its task bound from the current catalog. Historical completion and failed-tactic memory are version-aware.
- Standard-library tests live in `engine/tests/`. The bounded validation commands are `python3 -B -m unittest discover -s engine/tests -v` and a local Lean smoke check through `engine.verification`; no Ollama call or benchmark cycle is required.
- Bounded validation on 2026-11-26: all 16 unit tests passed; an approved point-symmetry proof passed with exactly the three allowed axioms; an intentional `simp` failure was classified `lean_error` with an unauthorized `sorryAx` audit; and both declarations in `BSDLab/Demo.lean` passed exact audits.

## Current limitations and backlog

- All actual tasks are known-result benchmarks/demonstrations, not novel BSD results. Agents currently select predefined tactics or compose sequences from an allowlist, not arbitrary proofs or independent conjectures. Some allowed tactics closely encode answers; compare against deterministic baselines.
- V0.2 uses SQLite and an in-process write lock, with a runner lock; legacy scripts must not write simultaneously. Audit migration, provenance, task versioning, restart behavior, retries and duplicate IDs. A passed historical event is not enough if the statement has changed.
- Lean exit code plus string-parsed `#print axioms` is useful for trusted code but not a robust security barrier against adversarial Lean. Need independent trusted checker, statement/dependency integrity, resource limits and isolation design before executing arbitrary model code.
- Public website is a periodically refreshed static record, not genuine streaming agent conversations. Manual git push required. No percentage toward solving BSD. Website's summary function explicitly slices assessments to 220 characters in the delivered HTML; AI output also limited (older critic 150 tokens, V0.2 256 with truncation flag). User asked to defer this nonurgent issue. Future fix: expandable full statements, source, verified results, full AI explanations with truncation indicator, failed attempts, dependencies, math rendering, safe public exports.
- Benchmark runner uses a fixed seed, small tasks and fixed model order. It saves each attempt separately with local report. Improve experimental design before declaring a winner.
- No mathematical advisor, external contribution workflow, distributed swarm, continuous live service or sponsor agreements yet confirmed.

## Remaining V0.4 milestone — reliable proof-search experiments

Start with read-only audit. Then implement a bounded, configurable evaluation runner (or extend current benchmark) with tests and reviewable diffs:
1. Inspect existing benchmark report and diagnose BENCH-03. Verify reference solutions to each evaluation task using trusted developer-written code; label failures in setup separately from model failures.
2. Add a larger, versioned, held-out suite of known Lean problems (aim 20–30 initially), varied difficulty and relevance. Do not silently change old task IDs or count benchmarks as discoveries.
3. Compare deterministic baseline tactics/search with the two local models. Same statement/attempt/time budget, explicit seeds, alternating model order or documented warm-up, per-model and per-task timings, invalid/duplicate responses, Lean outcomes, token counts where available, and model/version provenance. Distinguish cold load from inference if feasible. Report uncertainty and raw counts.
4. Add mocked tests for malformed responses, duplicate attempts, wrong/missing axiom reports, timeouts, no eligible tasks, and public ledger unchanged. Validate real Lean with a bounded smoke test; do not start full benchmark without approval.
5. Propose a separate sandbox design for broader proof generation (no host secrets, no network, resource caps, read-only math dependencies, immutable goal, trusted audit, separate candidate artifacts). Do not enable arbitrary AI code until reviewed and tested. Begin with a structured proof DSL over trusted templates if feasible.

Later: curriculum focused on actual BSD formalization gaps (consult mathematical literature and a number theorist); literature agent with cited sources; reviewed dependency DAG; bounded automatic task proposals with human approval; genuine public telemetry; contributor PR pipeline with CI; then scale models/compute and outreach. Preserve credible scientific claims and spend controls throughout.

## Suggested collaboration split

Founder owns direction, architecture, releases and proof engine. Friend can own independent QA/benchmark reproducibility, documentation and contribution workflow; later frontend improvements on a separate branch if desired. Each contributor uses their own checkout, branch and local database; do not synchronize SQLite via Git. Submit pull requests, review diffs and verification evidence, and coordinate who edits which files. No sharing credentials. Academic expert review is needed for research significance.

## First Codex prompt

Read AGENTS.md and PROJECT_CONTEXT.md and audit the current repository without editing anything. Inspect working tree, existing scripts, task library, local report if available, website schema, and proof verification logic. Compare with the handoff and identify discrepancies, bugs, and unsafe assumptions. Recommend a small V0.4 implementation plan focused on fair model benchmarking and robust bounded proof search. List files, tests, expected outputs, and scope. Do not commit, push, deploy, download models, alter the ledger, or execute AI-generated code. Wait for approval before making changes.
