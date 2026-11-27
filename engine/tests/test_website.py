from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / 'docs'
INDEX = DOCS / 'index.html'
SCRIPT = DOCS / 'assets' / 'observatory.js'
ADAPTER = DOCS / 'assets' / 'observatory-data.js'
STYLES = DOCS / 'assets' / 'observatory.css'
PLAN = DOCS / 'research-plan.json'
PHASE3_FIXTURE = ROOT / 'engine' / 'tests' / 'fixtures' / 'website_phase3.json'


class WebsiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = INDEX.read_text(encoding='utf-8')
        cls.script = SCRIPT.read_text(encoding='utf-8')
        cls.adapter = ADAPTER.read_text(encoding='utf-8')
        cls.styles = STYLES.read_text(encoding='utf-8')
        cls.plan = json.loads(PLAN.read_text(encoding='utf-8'))
        cls.real_export = json.loads((DOCS / 'research.json').read_text(encoding='utf-8'))
        cls.phase3_fixture = json.loads(PHASE3_FIXTURE.read_text(encoding='utf-8'))

    def test_observatory_has_required_interactive_surfaces(self):
        required_ids = {
            'agent-nodes', 'agent-inspector', 'activity-feed', 'activity-search',
            'activity-status', 'activity-role', 'pause-feed', 'refresh-data',
            'progress-summary', 'research-map', 'objective-detail',
            'scientific-evidence', 'demonstration-evidence', 'data-timestamp',
        }
        for identifier in required_ids:
            self.assertIn(f'id="{identifier}"', self.index)
        for role in (
            'Director', 'Retriever', 'Prover', 'Critic',
            'Lean Verifier', 'Research Memory',
        ):
            self.assertIn(role, self.adapter)
        self.assertIn('assets/observatory.css', self.index)
        self.assertIn('assets/observatory-data.js', self.index)
        self.assertIn('assets/observatory.js', self.index)
        self.assertEqual(3, self.index.count('?v=phase3-observatory'))

    def test_dynamic_content_uses_text_only_rendering(self):
        combined = self.script + self.adapter
        forbidden_sinks = (
            '.innerHTML', '.outerHTML', 'insertAdjacentHTML',
            'document.write', 'new Function(',
        )
        for sink in forbidden_sinks:
            self.assertNotIn(sink, combined)
        self.assertNotRegex(combined, r'(^|[^A-Za-z])eval\s*\(')
        self.assertIn('.textContent', combined)
        self.assertIn('function safeText', self.script)
        self.assertIn("object-src 'none'", self.index)
        self.assertNotRegex(combined, r'https?://')

    def test_migrated_production_export_preserves_historical_ledger(self):
        events = self.real_export['events']
        research = self.real_export['research']
        expected_digest = (
            '213e76cd1a7aaf8aead6d5c80de1daaf3705bc8f365801ce2a6de81b7136a39c'
        )
        self.assertEqual(42, len(events))
        self.assertTrue(all(isinstance(event, dict) for event in events))
        self.assertEqual(
            16,
            sum(event.get('agent') == 'Critic' for event in events),
        )
        self.assertEqual(1, self.real_export['schema_version'])
        self.assertEqual(expected_digest, self.real_export['snapshot']['historical_sequence_sha256'])
        canonical_events = ''.join(
            json.dumps(
                event,
                sort_keys=True,
                separators=(',', ':'),
                ensure_ascii=False,
            ) + '\n'
            for event in events
        )
        self.assertEqual(expected_digest, hashlib.sha256(canonical_events.encode()).hexdigest())
        self.assertEqual(2, len(research['runs']))
        self.assertEqual(18, len(research['task_versions']))
        self.assertEqual(26, len(research['attempts']))
        self.assertEqual(16, len(research['reviews']))
        self.assertTrue(all(run['status'] == 'completed' for run in research['runs']))
        self.assertEqual(
            17,
            sum(
                attempt['normalized_status'] == 'legacy_passed_unrevalidated'
                for attempt in research['attempts']
            ),
        )
        self.assertEqual(
            9,
            sum(
                attempt['normalized_status'] == 'legacy_failed_unclassified'
                for attempt in research['attempts']
            ),
        )
        self.assertTrue(all(not attempt['artifacts'] for attempt in research['attempts']))
        self.assertTrue(all(not attempt['retrieval'] for attempt in research['attempts']))
        self.assertIn('normalizedSnapshot', self.adapter)
        self.assertIn('legacySnapshot', self.adapter)
        self.assertIn("mode: 'historical-replay'", self.adapter)
        self.assertNotIn('/Users/', json.dumps(self.real_export))
        self.assertIn('record.normalizedStatus', self.script)

    def test_phase3_fixture_is_isolated_and_exercises_complete_evidence(self):
        fixture_metadata = self.phase3_fixture['fixture']
        self.assertTrue(fixture_metadata['isolated'])
        self.assertTrue(fixture_metadata['synthetic'])
        self.assertTrue(fixture_metadata['never_publish'])
        self.assertNotIn(str(PHASE3_FIXTURE.relative_to(ROOT)), self.index)
        attempt = self.phase3_fixture['research']['attempts'][0]
        self.assertEqual('verified', attempt['normalized_status'])
        self.assertEqual('passed', attempt['axiom_audit'])
        self.assertEqual(0, attempt['lean_returncode'])
        self.assertTrue(attempt['retrieval'])
        source = attempt['artifacts'][0]['source_text']
        self.assertTrue(source.endswith('-- END-OF-UNTRUNCATED-ISOLATED-FIXTURE\n'))
        self.assertIn('source_text', self.adapter)
        self.assertIn('axiom_audit', self.adapter)
        self.assertIn('retrieval', self.adapter)
        self.assertIn("!event.review_id && event.agent !== 'Critic'", self.adapter)

    def test_public_plan_is_review_only_and_does_not_claim_verification(self):
        self.assertEqual('review_only', self.plan['status'])
        self.assertFalse(self.plan['generated_activity'])
        self.assertEqual(6, len(self.plan['objectives']))
        self.assertEqual(
            {f'PILOT-{number:02d}' for number in range(1, 7)},
            {objective['id'] for objective in self.plan['objectives']},
        )
        for objective in self.plan['objectives']:
            self.assertFalse(objective['production_enabled'])
            self.assertEqual('proposed_requires_review', objective['status'])
            self.assertEqual('review_required', objective['preparation_status'])
            self.assertIsNone(objective['exact_lean_statement'])
        self.assertIn('Distance to proof</dt><dd>Unknown', self.index)
        self.assertIn('Ratios, never BSD percentages', self.index)

    def test_refresh_is_local_read_only_and_motion_is_bounded(self):
        self.assertIn("fetchJSON('research.json')", self.script)
        self.assertIn("fetchJSON('research-plan.json')", self.script)
        self.assertIn("cache: 'no-store'", self.script)
        self.assertIn('REFRESH_INTERVAL_MS = 15000', self.script)
        self.assertNotRegex(self.script, re.compile(r'fetch\([^)]*method\s*:', re.DOTALL))
        self.assertIn('@media (prefers-reduced-motion: reduce)', self.styles)
        self.assertIn('.network-lines path.has-activity', self.styles)
        self.assertIn('expandedRecordIds: new Set()', self.script)
        self.assertIn('state.expandedRecordIds.add(recordId)', self.script)
        self.assertNotIn('WebSocket', self.script)
        self.assertNotIn('EventSource', self.script)

    def test_sponsorship_section_is_explicit_and_does_not_invent_sponsors(self):
        self.assertIn('id="support"', self.index)
        self.assertIn('No sponsors announced', self.index)
        self.assertIn('Future approved sponsor', self.index)
        self.assertIn('BSDLAB#support-bsd-lab', self.index)
        self.assertIn('BSDLAB#contributing', self.index)
        self.assertIn('.support-section', self.styles)
        self.assertNotIn('<img', self.index.split('id="support"', 1)[1])


if __name__ == '__main__':
    unittest.main()
