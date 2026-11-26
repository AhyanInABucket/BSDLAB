CREATE TABLE IF NOT EXISTS legacy_events (
  seq INTEGER PRIMARY KEY,
  digest TEXT NOT NULL UNIQUE CHECK (length(digest) = 64),
  payload TEXT NOT NULL
);

CREATE TABLE schema_migrations (
  version INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  source_sha256 TEXT NOT NULL CHECK (length(source_sha256) = 64),
  applied_at TEXT NOT NULL,
  historical_event_count INTEGER NOT NULL CHECK (historical_event_count >= 0),
  historical_sequence_sha256 TEXT NOT NULL CHECK (length(historical_sequence_sha256) = 64)
);

CREATE TABLE database_metadata (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE research_runs (
  run_id TEXT PRIMARY KEY,
  run_kind TEXT NOT NULL CHECK (run_kind IN (
    'demonstration', 'benchmark', 'scientific_research',
    'manual_verification', 'migration_rehearsal'
  )),
  research_classification TEXT NOT NULL CHECK (research_classification IN (
    'historical_demonstration', 'demonstration', 'known_result_benchmark',
    'formalization', 'scientific_research'
  )),
  status TEXT NOT NULL CHECK (status IN ('active', 'completed', 'failed', 'interrupted')),
  started_at TEXT NOT NULL,
  finished_at TEXT,
  worker_count INTEGER NOT NULL DEFAULT 1 CHECK (worker_count BETWEEN 1 AND 2),
  environment_fingerprint TEXT CHECK (
    environment_fingerprint IS NULL OR length(environment_fingerprint) = 64
  ),
  model_name TEXT,
  model_digest TEXT,
  model_configuration_json TEXT NOT NULL,
  model_configuration_sha256 TEXT NOT NULL CHECK (length(model_configuration_sha256) = 64),
  run_configuration_json TEXT NOT NULL,
  run_configuration_sha256 TEXT NOT NULL CHECK (length(run_configuration_sha256) = 64),
  external_run_id TEXT UNIQUE,
  identity_origin TEXT NOT NULL CHECK (identity_origin IN ('generated', 'original', 'migration_assigned')),
  metadata_origin TEXT NOT NULL CHECK (metadata_origin IN ('original', 'inferred', 'mixed')),
  inferred_fields_json TEXT NOT NULL
);

CREATE TABLE mathematical_tasks (
  task_id TEXT PRIMARY KEY,
  title TEXT,
  task_kind TEXT NOT NULL CHECK (task_kind IN (
    'demonstration', 'known_result_benchmark', 'formalization', 'scientific_research'
  )),
  program TEXT,
  created_at TEXT NOT NULL,
  metadata_origin TEXT NOT NULL CHECK (metadata_origin IN ('original', 'trusted_catalog', 'inferred'))
);

CREATE TABLE task_versions (
  task_id TEXT NOT NULL,
  version INTEGER NOT NULL CHECK (version >= 1),
  statement TEXT NOT NULL,
  statement_sha256 TEXT NOT NULL CHECK (length(statement_sha256) = 64),
  declaration_name TEXT,
  imports_json TEXT NOT NULL,
  environment_fingerprint TEXT CHECK (
    environment_fingerprint IS NULL OR length(environment_fingerprint) = 64
  ),
  created_at TEXT NOT NULL,
  metadata_origin TEXT NOT NULL CHECK (metadata_origin IN ('original', 'trusted_catalog', 'inferred')),
  PRIMARY KEY (task_id, version),
  UNIQUE (task_id, statement_sha256),
  FOREIGN KEY (task_id) REFERENCES mathematical_tasks(task_id) ON DELETE RESTRICT
) WITHOUT ROWID;

CREATE TABLE proof_attempts (
  attempt_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  task_id TEXT,
  task_version INTEGER,
  attempt_number INTEGER CHECK (attempt_number IS NULL OR attempt_number >= 1),
  previous_attempt_id TEXT,
  normalized_status TEXT NOT NULL CHECK (normalized_status IN (
    'verified', 'lean_error', 'timeout', 'runner_error', 'source_rejected',
    'audit_missing', 'audit_ambiguous', 'unauthorized_axioms',
    'invalid_response', 'forbidden_action', 'missing_declaration',
    'elaboration_mismatch', 'unsolved_goals', 'resource_exhaustion',
    'infrastructure_error', 'legacy_passed_unrevalidated',
    'legacy_failed_unclassified'
  )),
  public_status TEXT NOT NULL CHECK (public_status IN ('passed', 'failed', 'unknown')),
  failure_class TEXT,
  selection_source TEXT,
  action_schema TEXT,
  action_schema_version INTEGER,
  action_json TEXT NOT NULL,
  statement_sha256 TEXT CHECK (statement_sha256 IS NULL OR length(statement_sha256) = 64),
  proof_source_sha256 TEXT CHECK (proof_source_sha256 IS NULL OR length(proof_source_sha256) = 64),
  environment_fingerprint TEXT CHECK (
    environment_fingerprint IS NULL OR length(environment_fingerprint) = 64
  ),
  model_name TEXT,
  model_digest TEXT,
  model_configuration_json TEXT NOT NULL,
  model_configuration_sha256 TEXT NOT NULL CHECK (length(model_configuration_sha256) = 64),
  verification_status TEXT NOT NULL,
  verifier_version TEXT,
  lean_returncode INTEGER,
  axioms_json TEXT NOT NULL,
  axiom_audit TEXT,
  verification_seconds REAL CHECK (verification_seconds IS NULL OR verification_seconds >= 0),
  budget_json TEXT NOT NULL,
  diagnostic_text TEXT,
  diagnostic_public TEXT,
  created_at TEXT NOT NULL,
  legacy_event_seq INTEGER UNIQUE,
  metadata_origin TEXT NOT NULL CHECK (metadata_origin IN ('original', 'inferred', 'mixed')),
  inferred_fields_json TEXT NOT NULL,
  CHECK ((task_id IS NULL AND task_version IS NULL) OR (task_id IS NOT NULL AND task_version IS NOT NULL)),
  FOREIGN KEY (run_id) REFERENCES research_runs(run_id) ON DELETE RESTRICT,
  FOREIGN KEY (task_id, task_version) REFERENCES task_versions(task_id, version) ON DELETE RESTRICT,
  FOREIGN KEY (previous_attempt_id) REFERENCES proof_attempts(attempt_id) ON DELETE RESTRICT,
  FOREIGN KEY (legacy_event_seq) REFERENCES legacy_events(seq) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX proof_attempt_identity
ON proof_attempts(run_id, task_id, task_version, attempt_number)
WHERE task_id IS NOT NULL AND attempt_number IS NOT NULL;

CREATE INDEX proof_attempt_task_history
ON proof_attempts(task_id, task_version, created_at, attempt_id);

CREATE TABLE mathematical_reviews (
  review_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  attempt_id TEXT,
  task_id TEXT,
  task_version INTEGER,
  reviewer_kind TEXT NOT NULL CHECK (reviewer_kind IN ('ai', 'human', 'system')),
  reviewer_name TEXT,
  model_name TEXT,
  status TEXT NOT NULL,
  assessment TEXT NOT NULL,
  advisory_only INTEGER NOT NULL DEFAULT 1 CHECK (advisory_only = 1),
  created_at TEXT NOT NULL,
  legacy_event_seq INTEGER UNIQUE,
  metadata_origin TEXT NOT NULL CHECK (metadata_origin IN ('original', 'inferred', 'mixed')),
  inferred_fields_json TEXT NOT NULL,
  CHECK ((task_id IS NULL AND task_version IS NULL) OR (task_id IS NOT NULL AND task_version IS NOT NULL)),
  FOREIGN KEY (run_id) REFERENCES research_runs(run_id) ON DELETE RESTRICT,
  FOREIGN KEY (attempt_id) REFERENCES proof_attempts(attempt_id) ON DELETE RESTRICT,
  FOREIGN KEY (task_id, task_version) REFERENCES task_versions(task_id, version) ON DELETE RESTRICT,
  FOREIGN KEY (legacy_event_seq) REFERENCES legacy_events(seq) ON DELETE RESTRICT
);

CREATE TABLE proof_artifacts (
  artifact_id TEXT PRIMARY KEY,
  attempt_id TEXT NOT NULL,
  relative_path TEXT NOT NULL,
  declaration_name TEXT,
  source_text TEXT NOT NULL,
  source_sha256 TEXT NOT NULL CHECK (length(source_sha256) = 64),
  statement_sha256 TEXT CHECK (statement_sha256 IS NULL OR length(statement_sha256) = 64),
  verification_status TEXT NOT NULL,
  axiom_audit TEXT,
  axioms_json TEXT NOT NULL,
  environment_fingerprint TEXT CHECK (
    environment_fingerprint IS NULL OR length(environment_fingerprint) = 64
  ),
  created_at TEXT NOT NULL,
  metadata_origin TEXT NOT NULL CHECK (metadata_origin IN ('original', 'generated', 'revalidated')),
  UNIQUE (attempt_id, source_sha256, declaration_name),
  FOREIGN KEY (attempt_id) REFERENCES proof_attempts(attempt_id) ON DELETE RESTRICT
);

CREATE TABLE proof_dependencies (
  artifact_id TEXT NOT NULL,
  dependency_order INTEGER NOT NULL CHECK (dependency_order >= 1),
  dependency_kind TEXT NOT NULL CHECK (dependency_kind IN (
    'lean_declaration', 'axiom', 'retrieved_declaration', 'verified_artifact'
  )),
  declaration_name TEXT,
  declaration_id TEXT,
  dependency_artifact_id TEXT,
  catalog_fingerprint TEXT,
  signature_sha256 TEXT CHECK (signature_sha256 IS NULL OR length(signature_sha256) = 64),
  PRIMARY KEY (artifact_id, dependency_order),
  FOREIGN KEY (artifact_id) REFERENCES proof_artifacts(artifact_id) ON DELETE RESTRICT,
  FOREIGN KEY (dependency_artifact_id) REFERENCES proof_artifacts(artifact_id) ON DELETE RESTRICT
) WITHOUT ROWID;

CREATE TABLE retrieval_queries (
  retrieval_id TEXT PRIMARY KEY,
  attempt_id TEXT NOT NULL,
  catalog_profile TEXT NOT NULL,
  catalog_fingerprint TEXT NOT NULL CHECK (length(catalog_fingerprint) = 64),
  query_text TEXT NOT NULL,
  retrieval_mode TEXT NOT NULL CHECK (retrieval_mode IN ('name', 'combined')),
  result_limit INTEGER NOT NULL CHECK (result_limit BETWEEN 1 AND 100),
  query_sha256 TEXT NOT NULL CHECK (length(query_sha256) = 64),
  created_at TEXT NOT NULL,
  FOREIGN KEY (attempt_id) REFERENCES proof_attempts(attempt_id) ON DELETE RESTRICT
);

CREATE TABLE retrieval_results (
  retrieval_id TEXT NOT NULL,
  rank INTEGER NOT NULL CHECK (rank >= 1),
  declaration_id TEXT NOT NULL,
  declaration_name TEXT NOT NULL,
  declaration_kind TEXT,
  module_name TEXT,
  signature_sha256 TEXT CHECK (signature_sha256 IS NULL OR length(signature_sha256) = 64),
  score REAL,
  PRIMARY KEY (retrieval_id, rank),
  UNIQUE (retrieval_id, declaration_id),
  FOREIGN KEY (retrieval_id) REFERENCES retrieval_queries(retrieval_id) ON DELETE RESTRICT
) WITHOUT ROWID;

CREATE TABLE research_events (
  event_seq INTEGER PRIMARY KEY,
  event_id TEXT NOT NULL UNIQUE,
  event_kind TEXT NOT NULL CHECK (event_kind IN ('attempt', 'review')),
  run_id TEXT NOT NULL,
  attempt_id TEXT,
  review_id TEXT,
  created_at TEXT NOT NULL,
  public_payload_json TEXT NOT NULL,
  public_payload_sha256 TEXT NOT NULL CHECK (length(public_payload_sha256) = 64),
  CHECK ((event_kind = 'attempt' AND attempt_id IS NOT NULL AND review_id IS NULL)
      OR (event_kind = 'review' AND review_id IS NOT NULL AND attempt_id IS NULL)),
  FOREIGN KEY (run_id) REFERENCES research_runs(run_id) ON DELETE RESTRICT,
  FOREIGN KEY (attempt_id) REFERENCES proof_attempts(attempt_id) ON DELETE RESTRICT,
  FOREIGN KEY (review_id) REFERENCES mathematical_reviews(review_id) ON DELETE RESTRICT
);

CREATE TABLE legacy_event_metadata (
  legacy_event_seq INTEGER PRIMARY KEY,
  normalized_kind TEXT NOT NULL CHECK (normalized_kind IN ('attempt', 'review', 'unclassified')),
  normalized_id TEXT,
  metadata_origin TEXT NOT NULL CHECK (metadata_origin IN ('original', 'inferred', 'mixed')),
  inferred_fields_json TEXT NOT NULL,
  imported_at TEXT NOT NULL,
  FOREIGN KEY (legacy_event_seq) REFERENCES legacy_events(seq) ON DELETE RESTRICT
) WITHOUT ROWID;

CREATE TRIGGER research_runs_identity_immutable
BEFORE UPDATE ON research_runs
WHEN NEW.run_id IS NOT OLD.run_id
  OR NEW.run_kind IS NOT OLD.run_kind
  OR NEW.research_classification IS NOT OLD.research_classification
  OR NEW.started_at IS NOT OLD.started_at
  OR NEW.worker_count IS NOT OLD.worker_count
  OR NEW.environment_fingerprint IS NOT OLD.environment_fingerprint
  OR NEW.model_name IS NOT OLD.model_name
  OR NEW.model_digest IS NOT OLD.model_digest
  OR NEW.model_configuration_json IS NOT OLD.model_configuration_json
  OR NEW.model_configuration_sha256 IS NOT OLD.model_configuration_sha256
  OR NEW.run_configuration_json IS NOT OLD.run_configuration_json
  OR NEW.run_configuration_sha256 IS NOT OLD.run_configuration_sha256
  OR NEW.external_run_id IS NOT OLD.external_run_id
  OR NEW.identity_origin IS NOT OLD.identity_origin
  OR NEW.metadata_origin IS NOT OLD.metadata_origin
  OR NEW.inferred_fields_json IS NOT OLD.inferred_fields_json
BEGIN
  SELECT RAISE(ABORT, 'research run identity and provenance are immutable');
END;

CREATE TRIGGER research_runs_terminal_immutable
BEFORE UPDATE ON research_runs
WHEN OLD.status != 'active'
BEGIN
  SELECT RAISE(ABORT, 'completed research runs are immutable');
END;

CREATE TRIGGER legacy_events_no_update BEFORE UPDATE ON legacy_events
BEGIN SELECT RAISE(ABORT, 'legacy events are immutable'); END;
CREATE TRIGGER legacy_events_no_delete BEFORE DELETE ON legacy_events
BEGIN SELECT RAISE(ABORT, 'legacy events are immutable'); END;
CREATE TRIGGER legacy_metadata_no_update BEFORE UPDATE ON legacy_event_metadata
BEGIN SELECT RAISE(ABORT, 'legacy metadata is immutable'); END;
CREATE TRIGGER legacy_metadata_no_delete BEFORE DELETE ON legacy_event_metadata
BEGIN SELECT RAISE(ABORT, 'legacy metadata is immutable'); END;
CREATE TRIGGER tasks_no_update BEFORE UPDATE ON mathematical_tasks
BEGIN SELECT RAISE(ABORT, 'mathematical tasks are immutable'); END;
CREATE TRIGGER tasks_no_delete BEFORE DELETE ON mathematical_tasks
BEGIN SELECT RAISE(ABORT, 'mathematical tasks are immutable'); END;
CREATE TRIGGER task_versions_no_update BEFORE UPDATE ON task_versions
BEGIN SELECT RAISE(ABORT, 'task versions are immutable'); END;
CREATE TRIGGER task_versions_no_delete BEFORE DELETE ON task_versions
BEGIN SELECT RAISE(ABORT, 'task versions are immutable'); END;
CREATE TRIGGER attempts_no_update BEFORE UPDATE ON proof_attempts
BEGIN SELECT RAISE(ABORT, 'proof attempts are immutable'); END;
CREATE TRIGGER attempts_no_delete BEFORE DELETE ON proof_attempts
BEGIN SELECT RAISE(ABORT, 'proof attempts are immutable'); END;
CREATE TRIGGER reviews_no_update BEFORE UPDATE ON mathematical_reviews
BEGIN SELECT RAISE(ABORT, 'mathematical reviews are immutable'); END;
CREATE TRIGGER reviews_no_delete BEFORE DELETE ON mathematical_reviews
BEGIN SELECT RAISE(ABORT, 'mathematical reviews are immutable'); END;
CREATE TRIGGER artifacts_no_update BEFORE UPDATE ON proof_artifacts
BEGIN SELECT RAISE(ABORT, 'proof artifacts are immutable'); END;
CREATE TRIGGER artifacts_no_delete BEFORE DELETE ON proof_artifacts
BEGIN SELECT RAISE(ABORT, 'proof artifacts are immutable'); END;
CREATE TRIGGER dependencies_no_update BEFORE UPDATE ON proof_dependencies
BEGIN SELECT RAISE(ABORT, 'proof dependencies are immutable'); END;
CREATE TRIGGER dependencies_no_delete BEFORE DELETE ON proof_dependencies
BEGIN SELECT RAISE(ABORT, 'proof dependencies are immutable'); END;
CREATE TRIGGER retrieval_queries_no_update BEFORE UPDATE ON retrieval_queries
BEGIN SELECT RAISE(ABORT, 'retrieval queries are immutable'); END;
CREATE TRIGGER retrieval_queries_no_delete BEFORE DELETE ON retrieval_queries
BEGIN SELECT RAISE(ABORT, 'retrieval queries are immutable'); END;
CREATE TRIGGER retrieval_results_no_update BEFORE UPDATE ON retrieval_results
BEGIN SELECT RAISE(ABORT, 'retrieval results are immutable'); END;
CREATE TRIGGER retrieval_results_no_delete BEFORE DELETE ON retrieval_results
BEGIN SELECT RAISE(ABORT, 'retrieval results are immutable'); END;
CREATE TRIGGER research_events_no_update BEFORE UPDATE ON research_events
BEGIN SELECT RAISE(ABORT, 'research events are immutable'); END;
CREATE TRIGGER research_events_no_delete BEFORE DELETE ON research_events
BEGIN SELECT RAISE(ABORT, 'research events are immutable'); END;
