# Third-party license audit

This is an engineering inventory, not legal advice. BSD Lab itself retains the repository's
Apache-2.0 license in `LICENSE`. The pinned packages in `lake-manifest.json` are fetched into
`.lake/packages/` and are not vendored into checkpoint commits.

| Package | Observed license file | License family |
|---|---|---|
| Mathlib, Batteries, Aesop, Qq, ProofWidgets, Plausible | package `LICENSE` | Apache-2.0 |
| PhysLean, DocGen4, ImportGraph, LeanSearchClient, BibtexQuery, LeanSQLite | package `LICENSE` | Apache-2.0 |
| Lean CLI, MD4Lean | package `LICENSE` | MIT |
| UnicodeBasic | `LICENSE-UNICODE` | Unicode data/software license |

Contributors must preserve copyright, license and attribution notices in upstream files. New copied
code or assets require a compatible license and an updated notice. The Clay reference PDFs remain
identified as official reference documents in their adjacent `README.md` files; they are not BSD
Lab software artifacts.
