# Independent retrieval evaluation preparation

The reviewer preparing the next BSD Lab retrieval evaluation must not use
`engine/retrieval/search_v11.py` to generate queries, expected declarations or
labels. The exposed V1.1 diagnostic data is not eligible for reuse.

## Dataset preparation

1. Use the pinned Lean and Mathlib environment as the authority. Select at least
   24 positive queries and 12 negative queries from mathematical families not
   used by the frozen B1 development set or the exposed V1.1 diagnostic set.
2. For each positive query, record an identifier, approved import profile,
   natural-language query and one or more required declaration groups. Confirm
   every gold declaration independently with source inspection and `#check` in
   the pinned environment. Record its exact name, signature and declaration
   identity from the authoritative catalog only after choosing the label.
3. For each negative query, record an identifier, approved import profile,
   query and reason that no usable result is expected. A search miss is not
   evidence that a theorem does not exist; negatives require separate source or
   expert review.
4. Keep evaluation labels hidden from the ranking implementer. Have a second
   reviewer check mathematical relevance, version identities and import-profile
   accessibility.
5. Canonicalize and freeze the reviewed JSON bytes, record their SHA-256, then
   update only the dataset fingerprint in `engine/retrieval/v11_protocol.json`.
   Do not change ranking code or labels after unblinding.

## Evaluation

Run the frozen B1 `name` baseline and frozen V1.1 `intelligent` ranking with the
same profile, result limits and dataset. Report Recall@5, Recall@10, mean
reciprocal rank, all-required-premises coverage, negative-case behavior, query
latency, index size, build time and peak memory. Preserve raw results and exact
implementation, catalog, protocol and dataset fingerprints. Report missing
results separately from reviewed non-existence evidence.
