(function () {
  'use strict';

  const Data = window.BSDLabData;
  const REFRESH_INTERVAL_MS = 15000;
  const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '::1']);
  const state = {
    snapshot: null,
    plan: null,
    network: null,
    researchMap: null,
    paused: false,
    loading: false,
    offline: false,
    selectedRole: null,
    selectedObjective: null,
    expandedRecordIds: new Set(),
  };

  const byId = id => document.getElementById(id);

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = safeText(text);
    return node;
  }

  function safeText(value) {
    return String(value ?? '')
      .replace(/\/Users\/[^/\s]+/g, '<home>')
      .replace(/\/home\/[^/\s]+/g, '<home>')
      .replace(/[A-Za-z]:\\Users\\[^\\\s]+/g, '<home>');
  }

  function display(value, fallback = 'Not recorded in this snapshot') {
    return typeof value === 'string' && value.length ? safeText(value) : fallback;
  }

  function timestamp(value) {
    const parsed = new Date(value);
    if (!Number.isFinite(parsed.getTime())) return 'Unknown timestamp';
    return parsed.toISOString().replace('T', ' ').replace('.000Z', 'Z');
  }

  function shortTimestamp(value) {
    const parsed = new Date(value);
    if (!Number.isFinite(parsed.getTime())) return 'Unknown time';
    return parsed.toISOString().replace('T', ' ').slice(0, 16) + ' UTC';
  }

  function statusLabel(stateName) {
    return {
      verified: 'Modern verified',
      historical: 'Historical pass',
      failed: 'Failed',
      timeout: 'Timed out',
      reviewed: 'Advisory review',
      pending: 'Pending / unknown',
      active: 'Active',
      blocked: 'Blocked',
    }[stateName] || display(stateName, 'Unknown');
  }

  function statusTag(stateName) {
    return element('span', `status-tag status-tag--${stateName}`, statusLabel(stateName));
  }

  function route() {
    const allowed = ['overview', 'network', 'activity', 'research', 'evidence', 'about'];
    const requested = window.location.hash.slice(1);
    const active = allowed.includes(requested) ? requested : 'overview';
    document.querySelectorAll('.view').forEach(view => view.classList.toggle('is-active', view.id === active));
    document.querySelectorAll('.main-nav a').forEach(link => {
      if (link.hash === `#${active}`) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
    window.scrollTo({ top: 0, behavior: 'auto' });
  }

  function modeLabel() {
    if (state.offline) return state.snapshot ? 'Offline · cached snapshot' : 'Offline';
    return {
      'live-local': 'Live local record',
      'published-snapshot': 'Published snapshot',
      'historical-replay': 'Historical replay',
    }[state.snapshot?.mode] || 'No snapshot';
  }

  function renderConnection() {
    const signal = byId('connection-signal');
    signal.classList.toggle('is-online', Boolean(state.snapshot) && !state.offline);
    signal.classList.toggle('is-offline', state.offline);
    byId('connection-label').textContent = state.offline
      ? state.snapshot ? 'Refresh unavailable; retained snapshot shown' : 'Research data unavailable'
      : state.snapshot ? 'Research data available' : 'Loading research snapshot';
    byId('source-mode').textContent = modeLabel();
    byId('data-timestamp').textContent = state.snapshot
      ? `Data timestamp: ${timestamp(state.snapshot.generatedAt)}`
      : 'Latest data timestamp unavailable';
    byId('refresh-state').textContent = state.paused
      ? 'Automatic refresh paused'
      : `Automatic refresh every ${REFRESH_INTERVAL_MS / 1000}s`;
    byId('feed-mode').textContent = state.snapshot
      ? `${modeLabel()} · ${state.snapshot.modeReason}`
      : 'Waiting for snapshot';
  }

  function renderMetrics() {
    if (!state.snapshot) return;
    const progress = Data.buildProgress(state.snapshot, state.plan || {});
    byId('metric-events').textContent = String(state.snapshot.records.length);
    byId('metric-scientific').textContent = String(progress.scientificVerified);
    byId('metric-demonstrations').textContent = String(progress.demonstrationPasses);
    byId('metric-failures').textContent = String(progress.failedAttempts);
  }

  function recordTitle(record) {
    return record.taskId || record.taskTitle || record.file || record.id;
  }

  function renderLatestActivity() {
    const container = byId('latest-activity');
    container.replaceChildren();
    if (!state.snapshot) {
      container.append(element('p', 'empty-state', 'Research record is not available.'));
      return;
    }
    const records = state.snapshot.records.slice().reverse().slice(0, 6);
    for (const record of records) {
      const item = element('button', 'pulse-item');
      item.type = 'button';
      item.addEventListener('click', () => openRecord(record.id));
      item.append(statusTag(record.state));
      const copy = element('span');
      copy.append(element('strong', '', `${record.agent} · ${recordTitle(record)}`));
      copy.append(element(
        'p',
        '',
        record.kind === 'review'
          ? display(record.assessment)
          : display(record.normalizedStatus, display(record.verificationStatus, record.status))
      ));
      item.append(copy, element('span', 'pulse-time', shortTimestamp(record.timestamp)));
      container.append(item);
    }
    if (!records.length) container.append(element('p', 'empty-state', 'No recorded events in this snapshot.'));
  }

  function progressItem(title, description, value, unknown = false) {
    const item = element('div', 'progress-item');
    const copy = element('div');
    copy.append(element('strong', '', title), element('p', '', description));
    item.append(copy, element('span', unknown ? 'progress-value progress-value--unknown' : 'progress-value', value));
    return item;
  }

  function renderProgress() {
    const container = byId('progress-summary');
    container.replaceChildren();
    if (!state.snapshot) {
      container.append(element('p', 'empty-state', 'Progress data unavailable.'));
      return;
    }
    const progress = Data.buildProgress(state.snapshot, state.plan || {});
    container.append(
      progressItem(
        'Formal pilot verification',
        progress.activatedPilotTotal
          ? 'Modern verified obligations divided by activated, versioned pilot obligations.'
          : 'No scientific pilot has been activated as an immutable task version.',
        `${progress.activatedPilotVerified} / ${progress.activatedPilotTotal}`
      ),
      progressItem(
        'Mathematical preparation',
        'Review-only proposals marked ready for activation; this is not proof verification.',
        `${progress.preparationReady} / ${progress.proposedTotal}`
      ),
      progressItem(
        'Verified scientific results',
        'Scientific-research artifacts with modern verification and axiom evidence.',
        String(progress.scientificVerified)
      ),
      progressItem(
        'Distance to complete BSD proof',
        'No meaningful percentage or numerical distance is known.',
        'Unknown',
        true
      )
    );
  }

  function renderNetwork() {
    if (!state.snapshot) return;
    state.network = Data.buildAgentNetwork(state.snapshot);
    const container = byId('agent-nodes');
    container.replaceChildren();
    for (const node of state.network.nodes) {
      const button = element('button', `agent-node${node.recordCount ? ' has-activity' : ''}`);
      button.type = 'button';
      button.dataset.role = node.role;
      button.setAttribute('aria-pressed', String(state.selectedRole === node.role));
      button.append(
        element('span', 'node-type', 'Logical research role'),
        element('strong', 'node-name', node.role),
        element('span', 'node-state', node.recordCount ? `${node.recordCount} associated records` : 'No supporting record')
      );
      button.addEventListener('click', () => selectRole(node.role));
      container.append(button);
    }
    for (const edge of state.network.edges) {
      const path = byId(`edge-${edge.id}`);
      const label = byId(`label-${edge.id}`);
      path.classList.toggle('has-activity', edge.count > 0);
      label.textContent = edge.count > 0 ? `${edge.count} ${edge.label}` : 'No recorded flow';
    }
    if (!state.selectedRole) selectRole('Research Memory');
    else selectRole(state.selectedRole);
  }

  function inspectorRow(label, value) {
    const row = element('div', 'inspector-row');
    row.append(element('span', '', label), element('span', '', value));
    return row;
  }

  function selectRole(role) {
    if (!state.network) return;
    const node = state.network.nodes.find(item => item.role === role);
    if (!node) return;
    state.selectedRole = role;
    document.querySelectorAll('.agent-node').forEach(button => {
      const selected = button.dataset.role === role;
      button.classList.toggle('is-selected', selected);
      button.setAttribute('aria-pressed', String(selected));
    });
    byId('inspector-title').textContent = role;
    const inspector = byId('agent-inspector');
    inspector.replaceChildren();
    inspector.append(element('p', 'inspector-description', node.description));
    const grid = element('div', 'inspector-grid');
    grid.append(
      inspectorRow('Role type', 'Logical role'),
      inspectorRow('Associated records', String(node.recordCount)),
      inspectorRow('Tasks', node.taskIds.length ? node.taskIds.join(', ') : 'None recorded'),
      inspectorRow('Models in records', node.models.length ? node.models.join(', ') : 'No model recorded'),
      inspectorRow('Latest activity', node.latest ? shortTimestamp(node.latest.timestamp) : 'None recorded'),
      inspectorRow('Latest task', node.latest ? recordTitle(node.latest) : 'None recorded'),
      inspectorRow('Active-run records', String(node.activeRunRecords))
    );
    inspector.append(grid, element('p', 'process-note', node.processEvidence));
    if (node.records.length) {
      const records = element('div', 'event-section');
      records.append(element('h3', '', 'Associated research records'));
      const links = element('div', 'dependency-list');
      for (const record of node.records.slice().reverse().slice(0, 8)) {
        const button = element('button', 'status-tag', `${recordTitle(record)} · ${statusLabel(record.state)}`);
        button.type = 'button';
        button.addEventListener('click', () => openRecord(record.id));
        links.append(button);
      }
      records.append(links);
      inspector.append(records);
    }
  }

  function appendBlock(parent, title, value, code = false, fallback) {
    const section = element('section', 'event-section');
    section.append(element('h3', '', title));
    const present = typeof value === 'string' && value.length;
    const content = element(code ? 'pre' : 'div', code ? 'code-block' : 'text-block');
    content.textContent = present ? safeText(value) : fallback || 'Not recorded in this snapshot.';
    if (!present) content.classList.add('missing-field');
    section.append(content);
    parent.append(section);
  }

  function appendMetadata(parent, record) {
    const section = element('section', 'event-section');
    section.append(element('h3', '', 'Identity and provenance'));
    const list = element('dl', 'record-meta');
    const values = [
      ['Record ID', record.id],
      ['Run ID', record.runId],
      ['Task identity', record.taskId ? `${record.taskId}${record.taskVersion ? ` v${record.taskVersion}` : ''}` : 'Not recorded'],
      ['Classification', record.classification],
      ['Model', record.modelName || 'Not recorded'],
      ['Model digest', record.modelDigest || 'Not recorded'],
      ['Statement SHA-256', record.statementSha256 || 'Not recorded'],
      ['Proof source SHA-256', record.proofSourceSha256 || 'Not recorded'],
      ['Selection source', record.selectionSource || 'Not recorded'],
      ['Metadata origin', record.metadataOrigin],
    ];
    for (const [term, description] of values) {
      const row = element('div');
      row.append(element('dt', '', term), element('dd', '', description));
      list.append(row);
    }
    section.append(list);
    parent.append(section);
  }

  function appendArtifacts(parent, record) {
    const section = element('section', 'event-section');
    section.append(element('h3', '', 'Proof artifacts'));
    if (!record.artifacts.length) {
      const note = element('div', 'text-block missing-field');
      note.textContent = record.state === 'historical'
        ? 'No modern proof-source artifact was recorded. Historical pass status is not promoted to modern verification.'
        : 'No proof-source artifact was recorded for this event.';
      section.append(note);
      parent.append(section);
      return;
    }
    for (const artifact of record.artifacts) {
      const heading = element('p', 'text-block', `${display(artifact.declaration_name, 'Unnamed declaration')} · ${display(artifact.relative_path, 'No public path')} · SHA-256 ${display(artifact.source_sha256)}`);
      const source = element('pre', 'code-block');
      source.textContent = safeText(artifact.source_text || 'Source text not recorded.');
      section.append(heading, source);
    }
    parent.append(section);
  }

  function appendVerification(parent, record) {
    const details = [
      `Verification status: ${display(record.verificationStatus)}`,
      `Lean return code: ${record.leanReturncode === null ? 'Not recorded' : record.leanReturncode}`,
      `Verifier version: ${display(record.verifierVersion)}`,
      `Verification time: ${record.verificationSeconds === null ? 'Not recorded' : `${record.verificationSeconds}s`}`,
      `Axiom audit: ${display(record.axiomAudit)}`,
      `Axioms: ${record.axioms.length ? record.axioms.join(', ') : record.axiomAudit === 'passed' ? 'None reported' : 'Not recorded'}`,
    ].join('\n');
    appendBlock(parent, 'Lean verification and axiom audit', details, true);
    appendBlock(parent, 'Complete verifier output', record.diagnostic, true, 'Verifier output was not recorded in this snapshot.');
    if (record.failureClass || ['failed', 'timeout'].includes(record.state)) {
      appendBlock(
        parent,
        'Failure explanation',
        [
          `Failure class: ${display(record.failureClass, record.state === 'timeout' ? 'timeout' : 'Not classified')}`,
          `Recorded status: ${display(record.normalizedStatus, record.status)}`,
          '',
          record.diagnostic || 'No additional failure diagnostic was recorded.',
        ].join('\n'),
        true
      );
    }
  }

  function appendRetrieval(parent, record) {
    const section = element('section', 'event-section');
    section.append(element('h3', '', 'Retrieval provenance'));
    if (!record.retrieval.length) {
      section.append(element('div', 'text-block missing-field', 'No retrieval query is associated with this attempt.'));
      parent.append(section);
      return;
    }
    for (const query of record.retrieval) {
      const lines = [
        `Query: ${display(query.query_text)}`,
        `Mode: ${display(query.retrieval_mode)}`,
        `Catalog profile: ${display(query.catalog_profile)}`,
        `Catalog fingerprint: ${display(query.catalog_fingerprint)}`,
        `Query SHA-256: ${display(query.query_sha256)}`,
        'Results:',
      ];
      for (const result of Array.isArray(query.results) ? query.results : []) {
        lines.push(`  ${result.rank}. ${display(result.declaration_name)} [${display(result.declaration_kind, 'kind unknown')}] · ${display(result.module_name, 'module unknown')} · ${display(result.signature_sha256, 'signature hash unknown')}`);
      }
      const block = element('pre', 'code-block');
      block.textContent = safeText(lines.join('\n'));
      section.append(block);
    }
    parent.append(section);
  }

  function eventCard(record) {
    const details = element('details', 'event-card');
    details.dataset.recordId = record.id;
    details.open = state.expandedRecordIds.has(record.id);
    details.addEventListener('toggle', () => {
      if (details.open) state.expandedRecordIds.add(record.id);
      else state.expandedRecordIds.delete(record.id);
    });
    const summary = element('summary', 'event-summary');
    summary.append(
      element('span', 'event-time', shortTimestamp(record.timestamp)),
      element('span', 'event-agent', `${record.agent} / ${record.role}`)
    );
    const title = element('span', 'event-title');
    title.append(element('strong', '', recordTitle(record)), element('span', '', `${record.kind} · ${record.classification}`));
    summary.append(title, statusTag(record.state));
    const body = element('div', 'event-body');
    appendMetadata(body, record);
    appendBlock(body, 'Complete mathematical statement', record.statement, true, 'The mathematical statement was not recorded in this snapshot.');
    if (record.kind === 'review') {
      appendBlock(body, 'Complete advisory assessment', record.assessment, false, 'No assessment text was recorded.');
      if (record.assessmentTruncated) appendBlock(body, 'Source limitation', 'The original event marks this assessment as truncated before export.', false);
    } else {
      appendBlock(body, 'Approved action record', JSON.stringify(record.action, null, 2), true, 'No action record was preserved.');
      appendArtifacts(body, record);
      appendVerification(body, record);
      appendRetrieval(body, record);
      appendBlock(
        body,
        'Proof dependencies',
        record.dependencies.length ? JSON.stringify(record.dependencies, null, 2) : '',
        true,
        'No structured proof dependencies were recorded.'
      );
    }
    details.append(summary, body);
    return details;
  }

  function matchingRecords() {
    if (!state.snapshot) return [];
    const query = byId('activity-search').value.trim().toLocaleLowerCase();
    const status = byId('activity-status').value;
    const role = byId('activity-role').value;
    return state.snapshot.records.slice().reverse().filter(record => {
      if (status !== 'all' && record.state !== status) return false;
      if (role !== 'all' && record.role !== role) return false;
      return !query || Data.recordText(record).includes(query);
    });
  }

  function renderActivity() {
    const container = byId('activity-feed');
    container.replaceChildren();
    const records = matchingRecords();
    byId('activity-count').textContent = state.snapshot
      ? `Showing ${records.length} of ${state.snapshot.records.length} recorded events`
      : 'No records loaded';
    for (const record of records) container.append(eventCard(record));
    if (!records.length) container.append(element('p', 'empty-state', state.snapshot ? 'No records match the current filters.' : 'Research record unavailable.'));
  }

  function openRecord(recordId) {
    window.location.hash = 'activity';
    state.expandedRecordIds.add(recordId);
    renderActivity();
    window.setTimeout(() => {
      const record = Array.from(document.querySelectorAll('[data-record-id]')).find(node => node.dataset.recordId === recordId);
      if (!record) return;
      record.open = true;
      record.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 20);
  }

  function renderResearchMap() {
    const container = byId('research-map');
    container.replaceChildren();
    if (!state.snapshot || !state.plan) {
      container.append(element('p', 'empty-state', 'Research-map data is unavailable.'));
      return;
    }
    state.researchMap = Data.buildResearchMap(state.snapshot, state.plan);
    for (const branch of state.researchMap.branches) {
      const section = element('section', 'research-branch');
      const head = element('div', 'branch-head');
      head.append(element('span', 'branch-id', branch.id));
      const copy = element('div');
      copy.append(element('h2', '', branch.title), element('p', '', branch.description));
      head.append(copy);
      const objectives = element('div', 'branch-objectives');
      for (const objective of branch.objectives) {
        const button = element('button', 'objective-card');
        button.type = 'button';
        button.dataset.objectiveId = objective.id;
        button.append(
          element('span', `objective-status objective-status--${objective.status}`, objective.status === 'failed' ? 'Failed attempt' : objective.status),
          element('strong', '', `${objective.id} · ${objective.title}`),
          element('small', '', objective.activated ? 'Activated task version recorded' : 'Review-only proposal; not activated')
        );
        button.addEventListener('click', () => selectObjective(objective.id));
        objectives.append(button);
      }
      section.append(head, objectives);
      container.append(section);
    }
    if (!state.selectedObjective && state.researchMap.objectives.length) selectObjective(state.researchMap.objectives[0].id);
    else if (state.selectedObjective) selectObjective(state.selectedObjective);
  }

  function detailSection(parent, title, content, code = false) {
    const section = element('section', 'event-section');
    section.append(element('h3', '', title));
    const block = element(code ? 'pre' : 'div', code ? 'code-block' : 'text-block');
    block.textContent = safeText(content || 'Not recorded.');
    if (!content) block.classList.add('missing-field');
    section.append(block);
    parent.append(section);
  }

  function selectObjective(objectiveId) {
    if (!state.researchMap) return;
    const objective = state.researchMap.objectives.find(item => item.id === objectiveId);
    if (!objective) return;
    state.selectedObjective = objectiveId;
    const dependencies = new Set(objective.planning_dependencies || []);
    document.querySelectorAll('.objective-card').forEach(card => {
      const selected = card.dataset.objectiveId === objectiveId;
      const dependency = dependencies.has(card.dataset.objectiveId);
      card.classList.toggle('is-selected', selected);
      card.classList.toggle('is-dependency', dependency);
      card.classList.toggle('is-muted', !selected && !dependency && dependencies.size > 0);
    });
    byId('objective-title').textContent = `${objective.id} · ${objective.title}`;
    const detail = byId('objective-detail');
    detail.replaceChildren();
    detail.append(statusTag(objective.status));
    const grid = element('div', 'inspector-grid');
    grid.append(
      inspectorRow('Proposal revision', String(objective.proposal_revision)),
      inspectorRow('Classification', objective.classification),
      inspectorRow('Production enabled', objective.production_enabled ? 'Yes' : 'No'),
      inspectorRow('Task version activated', objective.activated ? 'Yes' : 'No'),
      inspectorRow('Associated records', String(objective.records.length)),
      inspectorRow('Supporting proof artifacts', String(objective.supportingProofs.length))
    );
    detail.append(grid);
    detailSection(detail, 'Mathematical statement', objective.mathematical_statement);
    detailSection(detail, 'Exact Lean statement', objective.exact_lean_statement, true);
    detailSection(detail, 'Acceptance gate', objective.acceptance);
    detailSection(detail, 'Planning dependencies', (objective.planning_dependencies || []).join('\n'), true);
    detailSection(detail, 'Candidate Lean anchors', (objective.candidate_lean_anchors || []).join('\n'), true);
    if (objective.records.length) {
      const records = element('section', 'event-section');
      records.append(element('h3', '', 'Associated research records'));
      const links = element('div', 'dependency-list');
      for (const record of objective.records.slice().reverse()) {
        const button = element('button', 'status-tag', `${record.id} · ${statusLabel(record.state)}`);
        button.type = 'button';
        button.addEventListener('click', () => openRecord(record.id));
        links.append(button);
      }
      records.append(links);
      detail.append(records);
    }
  }

  function evidenceCard(record) {
    const details = element('details', 'evidence-card');
    const summary = element('summary');
    summary.append(element('strong', '', recordTitle(record)), element('span', '', `${statusLabel(record.state)} · ${shortTimestamp(record.timestamp)}`));
    details.append(summary);
    const body = element('div', 'event-section');
    body.append(element('p', '', record.isModernVerified
      ? 'Modern artifact with source and axiom evidence.'
      : 'Historical demonstration record; not a modern verified artifact.'));
    appendBlock(body, 'Statement', record.statement, true, 'Statement not recorded.');
    if (record.artifacts.length) appendArtifacts(body, record);
    else appendBlock(body, 'Recorded action', JSON.stringify(record.action, null, 2), true, 'No action recorded.');
    details.append(body);
    return details;
  }

  function renderEvidence() {
    const scientific = byId('scientific-evidence');
    const demonstrations = byId('demonstration-evidence');
    scientific.replaceChildren();
    demonstrations.replaceChildren();
    if (!state.snapshot) return;
    const attempts = state.snapshot.records.filter(record => record.kind === 'attempt');
    const scientificRecords = attempts.filter(record => record.isModernVerified && record.classification === 'scientific_research');
    const demonstrationRecords = attempts.filter(record => record.publicStatus === 'passed' && ['demonstration', 'historical_demonstration'].includes(record.classification));
    byId('scientific-count').textContent = String(scientificRecords.length);
    byId('demonstration-count').textContent = String(demonstrationRecords.length);
    for (const record of scientificRecords.slice().reverse()) scientific.append(evidenceCard(record));
    for (const record of demonstrationRecords.slice().reverse()) demonstrations.append(evidenceCard(record));
    if (!scientificRecords.length) scientific.append(element('p', 'empty-state', 'No verified scientific result is present in this snapshot.'));
    if (!demonstrationRecords.length) demonstrations.append(element('p', 'empty-state', 'No passed demonstration or benchmark is present in this snapshot.'));
  }

  function renderAll() {
    renderConnection();
    renderMetrics();
    renderLatestActivity();
    renderProgress();
    renderNetwork();
    renderActivity();
    renderResearchMap();
    renderEvidence();
  }

  async function fetchJSON(path) {
    const response = await fetch(path, { cache: 'no-store', headers: { Accept: 'application/json' } });
    if (!response.ok) throw new Error(`${path} returned HTTP ${response.status}`);
    return response.json();
  }

  async function refresh(force = false) {
    if (state.loading || (state.paused && !force)) return;
    state.loading = true;
    byId('refresh-data').disabled = true;
    try {
      const requests = [fetchJSON('research.json')];
      if (!state.plan) requests.push(fetchJSON('research-plan.json'));
      const results = await Promise.all(requests);
      const raw = results[0];
      if (results[1]) state.plan = results[1];
      state.snapshot = Data.normalizeSnapshot(raw, {
        fetchedAt: new Date().toISOString(),
        isLocal: LOCAL_HOSTS.has(window.location.hostname),
      });
      state.offline = false;
      renderAll();
    } catch (error) {
      state.offline = true;
      renderConnection();
      if (!state.snapshot) {
        byId('latest-activity').replaceChildren(element('p', 'empty-state', 'Serve the docs directory over HTTP to load the research snapshot.'));
        byId('activity-feed').replaceChildren(element('p', 'empty-state', `Research data unavailable: ${error.message}`));
      }
    } finally {
      state.loading = false;
      byId('refresh-data').disabled = false;
    }
  }

  function togglePause() {
    state.paused = !state.paused;
    const button = byId('pause-feed');
    button.setAttribute('aria-pressed', String(state.paused));
    button.textContent = state.paused ? 'Resume refresh' : 'Pause refresh';
    renderConnection();
  }

  window.addEventListener('hashchange', route);
  byId('activity-search').addEventListener('input', renderActivity);
  byId('activity-status').addEventListener('change', renderActivity);
  byId('activity-role').addEventListener('change', renderActivity);
  byId('pause-feed').addEventListener('click', togglePause);
  byId('refresh-data').addEventListener('click', () => refresh(true));

  route();
  renderConnection();
  refresh(true);
  window.setInterval(() => refresh(false), REFRESH_INTERVAL_MS);
}());
