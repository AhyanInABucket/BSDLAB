# Future Linux execution architecture

The current Mac runner fails closed with Seatbelt. A future Linux worker should preserve the same
restricted proof language and add an independently reviewed operating-system boundary:

1. An unprivileged coordinator writes one immutable task bundle to a fresh work directory.
2. A rootless container or sandbox starts with no network namespace, a read-only pinned Lean image,
   a read-only task source and one size-limited writable output mount.
3. The worker has a non-root UID, no host socket, no secrets, a read-only root filesystem, dropped
   capabilities, `no_new_privs`, a restrictive seccomp profile and cgroup CPU/memory/process limits.
4. A separate verifier checks source, theorem identity, Lean result, axiom audit and artifact hashes.
5. Only signed or hash-pinned evidence crosses into the review queue. Publication and production
   database promotion remain separate human-approved actions.

Container availability alone is not enough. Before activation, harmless fixtures must demonstrate
network denial, unrelated-file denial, write confinement, timeout and memory cleanup, fork limits,
path redaction and restore behavior. Mac experiments remain blocked if their Seatbelt preflight
fails; Linux support must not weaken that fail-closed behavior.
