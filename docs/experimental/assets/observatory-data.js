(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.BSDLabData = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const ROLE_ORDER = ['Director', 'Retriever', 'Prover', 'Critic', 'Lean Verifier', 'Research Memory'];

  function isObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
  }

  function array(value) {
    return Array.isArray(value) ? value.filter(isObject) : [];
  }

  function string(value, fallback = '') {
    return typeof value === 'string' && value.length ? value : fallback;
  }

  function taskKey(taskId, version) {
    return `${string(taskId)}::${Number.isInteger(version) ? version : ''}`;
  }

  function compareTime(left, right) {
    return Date.parse(string(left.timestamp || left.createdAt)) - Date.parse(string(right.timestamp || right.createdAt));
  }

  function latest(records) {
    return records.length ? records.slice().sort(compareTime).at(-1) : null;
  }

  function unique(values) {
    return Array.from(new Set(values.filter(Boolean))).sort((left, right) => left.localeCompare(right));
  }

  function legacyRecord(event, index) {
    const isReview = string(event.agent) === 'Critic' || string(event.status) === 'reviewed';
    const status = string(event.status, 'unknown');
    let state = status;
    if (isReview) state = 'reviewed';
    else if (status === 'passed') state = 'historical';
    else if (status === 'failed') state = 'failed';
    return {
      id: `legacy-event-${index + 1}`,
      sequence: index + 1,
      kind: isReview ? 'review' : 'attempt',
      sourceKind: 'legacy',
      agent: string(event.agent, isReview ? 'Critic' : 'Recorded agent'),
      role: isReview ? 'Critic' : string(event.agent) === 'Manual demonstration' ? 'Lean Verifier' : 'Prover',
      status,
      state,
      publicStatus: status,
      normalizedStatus: null,
      timestamp: string(event.timestamp),
      runId: string(event.run_id),
      runStatus: 'historical',
      taskId: string(event.task),
      taskVersion: null,
      taskTitle: string(event.task, string(event.file, 'Unversioned historical record')),
      classification: string(event.classification, 'unclassified'),
      statement: string(event.statement),
      statementSha256: null,
      imports: [],
      modelName: string(event.model),
      modelDigest: null,
      selectionSource: string(event.selection_source),
      action: event.tactic ? { tactic: String(event.tactic) } : {},
      file: string(event.file),
      proofSourceSha256: null,
      artifacts: [],
      dependencies: [],
      verificationStatus: status,
      verifierVersion: null,
      leanReturncode: null,
      axioms: [],
      axiomAudit: null,
      verificationSeconds: typeof event.verification_seconds === 'number' ? event.verification_seconds : null,
      diagnostic: string(event.output),
      failureClass: status === 'failed' ? 'legacy_unclassified_failure' : null,
      assessment: string(event.assessment),
      assessmentTruncated: event.assessment_truncated === true,
      retrieval: [],
      metadataOrigin: 'original',
      inferredFields: [],
      isModernVerified: false,
      raw: event,
    };
  }

  function normalizedSnapshot(data, fetchedAt, isLocal) {
    const research = isObject(data.research) ? data.research : {};
    const events = array(data.events);
    const runs = array(research.runs);
    const taskVersions = array(research.task_versions);
    const attempts = array(research.attempts);
    const reviews = array(research.reviews);
    const runById = new Map(runs.map(run => [string(run.run_id), run]));
    const taskByKey = new Map(taskVersions.map(task => [taskKey(task.task_id, task.version), task]));
    const eventByAttempt = new Map(
      events
        .filter(event => event.attempt_id && !event.review_id && event.agent !== 'Critic')
        .map(event => [string(event.attempt_id), event])
    );
    const eventByReview = new Map(events.filter(event => event.review_id).map(event => [string(event.review_id), event]));
    const legacyBySequence = new Map(events.map((event, index) => [index + 1, event]));

    const attemptRecords = attempts.map((attempt, index) => {
      const legacy = eventByAttempt.get(string(attempt.attempt_id))
        || legacyBySequence.get(attempt.legacy_event_seq)
        || {};
      const task = taskByKey.get(taskKey(attempt.task_id, attempt.task_version)) || {};
      const run = runById.get(string(attempt.run_id)) || {};
      const artifacts = array(attempt.artifacts);
      const dependencies = artifacts.flatMap(artifact => array(artifact.dependencies));
      const normalizedStatus = string(attempt.normalized_status, string(attempt.verification_status, 'unknown'));
      const publicStatus = string(attempt.public_status, string(legacy.status, 'unknown'));
      let state = 'failed';
      if (normalizedStatus === 'verified') state = 'verified';
      else if (normalizedStatus === 'legacy_passed_unrevalidated') state = 'historical';
      else if (normalizedStatus === 'timeout') state = 'timeout';
      else if (publicStatus === 'unknown') state = 'pending';
      const modernVerified = normalizedStatus === 'verified'
        && string(attempt.axiom_audit) === 'passed'
        && artifacts.some(artifact => string(artifact.source_text) && string(artifact.source_sha256));
      const action = isObject(attempt.action) ? attempt.action : {};
      const agent = string(legacy.agent, action.operation === 'verify_existing_file' ? 'Manual demonstration' : 'Prover');
      return {
        id: string(attempt.attempt_id, `normalized-attempt-${index + 1}`),
        sequence: Number.isInteger(attempt.legacy_event_seq) ? attempt.legacy_event_seq : null,
        kind: 'attempt',
        sourceKind: attempt.legacy_event_seq ? 'legacy-normalized' : 'normalized',
        agent,
        role: agent === 'Manual demonstration' ? 'Lean Verifier' : 'Prover',
        status: publicStatus,
        state,
        publicStatus,
        normalizedStatus,
        timestamp: string(attempt.created_at, string(legacy.timestamp)),
        runId: string(attempt.run_id),
        runStatus: string(run.status, 'unknown'),
        taskId: string(attempt.task_id, string(legacy.task)),
        taskVersion: Number.isInteger(attempt.task_version) ? attempt.task_version : null,
        taskTitle: string(task.title, string(attempt.task_id, string(legacy.file, 'Unversioned task'))),
        taskKind: string(task.task_kind),
        classification: string(run.research_classification, string(task.task_kind, string(legacy.classification, 'unclassified'))),
        statement: string(task.statement, string(legacy.statement)),
        statementSha256: string(attempt.statement_sha256, string(task.statement_sha256)),
        imports: Array.isArray(task.imports) ? task.imports.filter(value => typeof value === 'string') : [],
        modelName: string(attempt.model_name, string(legacy.model)),
        modelDigest: string(attempt.model_digest),
        selectionSource: string(attempt.selection_source, string(legacy.selection_source)),
        action,
        file: string(artifacts[0] && artifacts[0].relative_path, string(legacy.file)),
        proofSourceSha256: string(attempt.proof_source_sha256),
        artifacts,
        dependencies,
        verificationStatus: string(attempt.verification_status),
        verifierVersion: string(attempt.verifier_version),
        leanReturncode: Number.isInteger(attempt.lean_returncode) ? attempt.lean_returncode : null,
        axioms: Array.isArray(attempt.axioms) ? attempt.axioms.filter(value => typeof value === 'string') : [],
        axiomAudit: string(attempt.axiom_audit),
        verificationSeconds: typeof attempt.verification_seconds === 'number' ? attempt.verification_seconds : null,
        diagnostic: string(attempt.diagnostic_public, string(legacy.output)),
        failureClass: string(attempt.failure_class),
        assessment: '',
        assessmentTruncated: false,
        retrieval: array(attempt.retrieval),
        metadataOrigin: string(attempt.metadata_origin, 'original'),
        inferredFields: Array.isArray(attempt.inferred_fields) ? attempt.inferred_fields.filter(value => typeof value === 'string') : [],
        isModernVerified: modernVerified,
        raw: attempt,
      };
    });

    const reviewRecords = reviews.map((review, index) => {
      const legacy = eventByReview.get(string(review.review_id))
        || legacyBySequence.get(review.legacy_event_seq)
        || {};
      const task = taskByKey.get(taskKey(review.task_id, review.task_version)) || {};
      const run = runById.get(string(review.run_id)) || {};
      return {
        id: string(review.review_id, `normalized-review-${index + 1}`),
        sequence: Number.isInteger(review.legacy_event_seq) ? review.legacy_event_seq : null,
        kind: 'review',
        sourceKind: review.legacy_event_seq ? 'legacy-normalized' : 'normalized',
        agent: string(review.reviewer_name, string(legacy.agent, 'Critic')),
        role: 'Critic',
        status: string(review.status, string(legacy.status, 'reviewed')),
        state: 'reviewed',
        publicStatus: string(review.status, 'reviewed'),
        normalizedStatus: null,
        timestamp: string(review.created_at, string(legacy.timestamp)),
        runId: string(review.run_id),
        runStatus: string(run.status, 'unknown'),
        taskId: string(review.task_id, string(legacy.task)),
        taskVersion: Number.isInteger(review.task_version) ? review.task_version : null,
        taskTitle: string(task.title, string(review.task_id, 'Review')),
        taskKind: string(task.task_kind),
        classification: string(run.research_classification, string(task.task_kind, string(legacy.classification, 'unclassified'))),
        statement: string(task.statement, string(legacy.statement)),
        statementSha256: string(task.statement_sha256),
        imports: Array.isArray(task.imports) ? task.imports.filter(value => typeof value === 'string') : [],
        modelName: string(review.model_name, string(legacy.model)),
        modelDigest: '',
        selectionSource: '',
        action: {},
        file: '',
        proofSourceSha256: '',
        artifacts: [],
        dependencies: [],
        verificationStatus: 'advisory_review',
        verifierVersion: '',
        leanReturncode: null,
        axioms: [],
        axiomAudit: '',
        verificationSeconds: null,
        diagnostic: '',
        failureClass: '',
        assessment: string(review.assessment, string(legacy.assessment)),
        assessmentTruncated: legacy.assessment_truncated === true,
        retrieval: [],
        metadataOrigin: string(review.metadata_origin, 'original'),
        inferredFields: Array.isArray(review.inferred_fields) ? review.inferred_fields.filter(value => typeof value === 'string') : [],
        isModernVerified: false,
        raw: review,
      };
    });

    const records = attemptRecords.concat(reviewRecords).sort(compareTime);
    const activeRuns = runs.filter(run => run.status === 'active');
    const mode = activeRuns.length && isLocal ? 'live-local' : 'published-snapshot';
    return {
      schemaVersion: Number.isInteger(data.schema_version) ? data.schema_version : 1,
      mode,
      modeReason: activeRuns.length
        ? isLocal
          ? 'The local export contains an active run. This is recorded state, not a process heartbeat.'
          : 'The published snapshot contains a run marked active; current process state is unknown.'
        : 'Versioned Phase 3 snapshot; no active run is recorded.',
      fetchedAt,
      generatedAt: string(data.snapshot && data.snapshot.generated_at, latest(records)?.timestamp || fetchedAt),
      historicalEventCount: Number.isInteger(data.snapshot && data.snapshot.historical_event_count)
        ? data.snapshot.historical_event_count
        : events.length,
      historicalSequenceSha256: string(data.snapshot && data.snapshot.historical_sequence_sha256),
      records,
      runs,
      taskVersions,
      rawEvents: events,
    };
  }

  function legacySnapshot(data, fetchedAt) {
    const events = array(data.events);
    const records = events.map(legacyRecord).sort(compareTime);
    return {
      schemaVersion: 0,
      mode: 'historical-replay',
      modeReason: 'Legacy published event replay. It contains no active-run or process-heartbeat data.',
      fetchedAt,
      generatedAt: latest(records)?.timestamp || fetchedAt,
      historicalEventCount: records.length,
      historicalSequenceSha256: '',
      records,
      runs: [],
      taskVersions: [],
      rawEvents: events,
    };
  }

  function normalizeSnapshot(data, options = {}) {
    if (!isObject(data) || !Array.isArray(data.events)) throw new TypeError('Research export must contain an events array.');
    const fetchedAt = string(options.fetchedAt, new Date().toISOString());
    const isLocal = options.isLocal === true;
    if (Number.isInteger(data.schema_version) && data.schema_version >= 1 && isObject(data.research)) {
      return normalizedSnapshot(data, fetchedAt, isLocal);
    }
    return legacySnapshot(data, fetchedAt);
  }

  function recordText(record) {
    const artifactText = record.artifacts.map(artifact => [artifact.declaration_name, artifact.source_text, artifact.source_sha256].join(' '));
    const retrievalText = record.retrieval.flatMap(query => [query.query_text].concat(array(query.results).map(result => [result.declaration_name, result.module_name].join(' '))));
    return [
      record.agent, record.role, record.status, record.state, record.taskId, record.taskTitle,
      record.statement, record.statementSha256, record.modelName, record.selectionSource,
      record.file, record.verificationStatus, record.axiomAudit, record.failureClass,
      record.diagnostic, record.assessment, record.axioms.join(' '),
      artifactText.join(' '), retrievalText.join(' '),
    ].join(' ').toLocaleLowerCase();
  }

  function buildAgentNetwork(snapshot) {
    const attempts = snapshot.records.filter(record => record.kind === 'attempt');
    const reviews = snapshot.records.filter(record => record.kind === 'review');
    const roleRecords = {
      Director: attempts.filter(record => record.selectionSource),
      Retriever: attempts.filter(record => record.retrieval.length),
      Prover: attempts.filter(record => record.agent !== 'Manual demonstration'),
      Critic: reviews,
      'Lean Verifier': attempts.filter(record => record.verificationStatus || record.status),
      'Research Memory': snapshot.records,
    };
    const activeRunIds = new Set(snapshot.runs.filter(run => run.status === 'active').map(run => string(run.run_id)));
    const nodes = ROLE_ORDER.map(role => {
      const records = roleRecords[role];
      const newest = latest(records);
      return {
        id: role.toLocaleLowerCase().replaceAll(' ', '-'),
        role,
        logicalRole: true,
        description: {
          Director: 'Selects approved tasks and bounded actions; selection provenance is shown when recorded.',
          Retriever: 'Returns verified declaration metadata. Retrieval is evidence lookup, not proof execution.',
          Prover: 'Attempts fixed statements using approved actions and records every outcome.',
          Critic: 'Produces advisory mathematical reviews that never override Lean verification.',
          'Lean Verifier': 'Compiles approved proof artifacts and records declaration-specific axiom audits.',
          'Research Memory': 'Stores immutable runs, task versions, attempts, reviews, artifacts and provenance.',
        }[role],
        records,
        recordCount: records.length,
        taskIds: unique(records.map(record => record.taskId)),
        models: unique(records.map(record => record.modelName)),
        latest: newest,
        activeRunRecords: records.filter(record => activeRunIds.has(record.runId)).length,
        processEvidence: 'No process heartbeat is exposed by the public research export.',
      };
    });
    const selectedAttempts = attempts.filter(record => record.selectionSource).length;
    const retrievalCount = attempts.reduce((count, record) => count + record.retrieval.length, 0);
    const verifiedCount = attempts.filter(record => record.verificationStatus || record.status).length;
    const reviewCount = reviews.length;
    const edges = [
      { id: 'director-prover', from: 'Director', to: 'Prover', count: selectedAttempts, label: 'recorded selections' },
      { id: 'retriever-prover', from: 'Retriever', to: 'Prover', count: retrievalCount, label: 'retrieval records' },
      { id: 'prover-verifier', from: 'Prover', to: 'Lean Verifier', count: verifiedCount, label: 'verification records' },
      { id: 'prover-critic', from: 'Prover', to: 'Critic', count: reviewCount, label: 'review records' },
      { id: 'verifier-memory', from: 'Lean Verifier', to: 'Research Memory', count: verifiedCount, label: 'stored verdicts' },
      { id: 'critic-memory', from: 'Critic', to: 'Research Memory', count: reviewCount, label: 'stored reviews' },
    ];
    return { nodes, edges };
  }

  function buildProgress(snapshot, plan) {
    const attempts = snapshot.records.filter(record => record.kind === 'attempt');
    const activatedPilots = snapshot.taskVersions.filter(task => /^PILOT-\d+$/.test(string(task.task_id)));
    const activatedKeys = new Set(activatedPilots.map(task => taskKey(task.task_id, task.version)));
    const verifiedKeys = new Set(
      attempts.filter(record => record.isModernVerified && activatedKeys.has(taskKey(record.taskId, record.taskVersion)))
        .map(record => taskKey(record.taskId, record.taskVersion))
    );
    const objectives = array(plan && plan.objectives);
    const prepared = objectives.filter(objective => objective.preparation_status === 'activation_ready').length;
    const scientific = attempts.filter(record => record.isModernVerified && record.classification === 'scientific_research');
    const formalization = attempts.filter(record => record.isModernVerified && record.classification === 'formalization');
    const demonstrations = attempts.filter(record => record.publicStatus === 'passed' && ['demonstration', 'historical_demonstration'].includes(record.classification));
    const benchmarks = attempts.filter(record => record.isModernVerified && record.classification === 'known_result_benchmark');
    return {
      activatedPilotTotal: activatedKeys.size,
      activatedPilotVerified: verifiedKeys.size,
      proposedTotal: objectives.length,
      preparationReady: prepared,
      scientificVerified: scientific.length,
      formalizationVerified: formalization.length,
      demonstrationPasses: demonstrations.length,
      benchmarkVerified: benchmarks.length,
      failedAttempts: attempts.filter(record => ['failed', 'timeout'].includes(record.state)).length,
    };
  }

  function buildResearchMap(snapshot, plan) {
    const objectives = array(plan && plan.objectives);
    const branches = array(plan && plan.branches);
    const recordsByTask = new Map();
    for (const record of snapshot.records) {
      if (!record.taskId) continue;
      if (!recordsByTask.has(record.taskId)) recordsByTask.set(record.taskId, []);
      recordsByTask.get(record.taskId).push(record);
    }
    const activeRuns = new Set(snapshot.runs.filter(run => run.status === 'active').map(run => string(run.run_id)));
    const mapped = objectives.map(objective => {
      const records = (recordsByTask.get(string(objective.id)) || []).slice().sort(compareTime);
      const attempts = records.filter(record => record.kind === 'attempt');
      const supportingProofs = attempts.flatMap(record => record.artifacts.filter(artifact => record.isModernVerified));
      let status = 'pending';
      if (objective.status === 'blocked') status = 'blocked';
      else if (attempts.some(record => record.isModernVerified)) status = 'verified';
      else if (attempts.some(record => activeRuns.has(record.runId))) status = 'active';
      else if (attempts.length && ['failed', 'timeout'].includes(attempts.at(-1).state)) status = 'failed';
      return {
        ...objective,
        status,
        records,
        attempts,
        supportingProofs,
        activated: snapshot.taskVersions.some(task => task.task_id === objective.id),
        latest: latest(records),
      };
    });
    const byId = new Map(mapped.map(objective => [objective.id, objective]));
    return {
      branches: branches.map(branch => ({
        ...branch,
        objectives: (Array.isArray(branch.objective_ids) ? branch.objective_ids : [])
          .map(id => byId.get(id))
          .filter(Boolean),
      })),
      objectives: mapped,
    };
  }

  return {
    ROLE_ORDER,
    normalizeSnapshot,
    recordText,
    buildAgentNetwork,
    buildProgress,
    buildResearchMap,
  };
}));
