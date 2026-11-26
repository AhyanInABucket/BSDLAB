from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from verification import (
    CandidateRejected,
    ProcessResult,
    classify_lean_result,
    parse_axiom_audit,
    render_candidate,
    sha256_text,
    verify_task_candidate,
)


DECLARATION = 'fixed_theorem'
STATEMENT = 'theorem fixed_theorem (x : ℚ) : x = x'
TASK = {
    'id': 'TEST-001',
    'version': 1,
    'name': DECLARATION,
    'statement': STATEMENT,
    'statement_sha256': sha256_text(STATEMENT),
    'imports': ('Mathlib',),
}


class VerificationTests(unittest.TestCase):
    def test_render_candidate_is_fixed_and_audited(self):
        source = render_candidate(DECLARATION, STATEMENT, ['rfl'])
        self.assertEqual(
            'import Mathlib\n\ntheorem fixed_theorem (x : ℚ) : x = x := by\n'
            '  rfl\n\n#print axioms fixed_theorem\n',
            source,
        )

    def test_raw_placeholders_and_multiline_steps_are_rejected(self):
        with self.assertRaises(CandidateRejected):
            render_candidate(DECLARATION, STATEMENT, ['sorry'])
        with self.assertRaises(CandidateRejected):
            render_candidate(DECLARATION, STATEMENT, ['rfl\n#eval 1'])

    def test_untrusted_import_is_rejected(self):
        with self.assertRaisesRegex(CandidateRejected, 'untrusted import'):
            render_candidate(DECLARATION, STATEMENT, ['rfl'], imports=('Unreviewed.Plugin',))

    def test_allowed_axioms_are_parsed_exactly(self):
        audit = parse_axiom_audit(
            "'fixed_theorem' depends on axioms: [propext, Classical.choice, Quot.sound]\n",
            DECLARATION,
        )
        self.assertEqual('passed', audit.status)
        self.assertEqual(('Classical.choice', 'Quot.sound', 'propext'), audit.axioms)

    def test_multiline_axiom_reports_are_parsed_exactly(self):
        audit = parse_axiom_audit(
            "'fixed_theorem' depends on axioms: [propext,\n"
            " Classical.choice,\n Quot.sound]\n",
            DECLARATION,
        )
        self.assertEqual('passed', audit.status)
        self.assertEqual(('Classical.choice', 'Quot.sound', 'propext'), audit.axioms)

    def test_no_axioms_is_accepted(self):
        audit = parse_axiom_audit(
            "'fixed_theorem' does not depend on any axioms\n",
            DECLARATION,
        )
        self.assertEqual('passed', audit.status)
        self.assertEqual((), audit.axioms)

    def test_unauthorized_missing_wrong_and_ambiguous_audits_are_rejected(self):
        unauthorized = parse_axiom_audit(
            "'fixed_theorem' depends on axioms: [propext, sorryAx]\n",
            DECLARATION,
        )
        self.assertEqual('unauthorized', unauthorized.status)
        self.assertEqual('missing', parse_axiom_audit('', DECLARATION).status)
        self.assertEqual(
            'missing',
            parse_axiom_audit("'other' does not depend on any axioms\n", DECLARATION).status,
        )
        duplicate = (
            "'fixed_theorem' does not depend on any axioms\n"
            "'fixed_theorem' does not depend on any axioms\n"
        )
        self.assertEqual('ambiguous', parse_axiom_audit(duplicate, DECLARATION).status)

    def test_result_classification_keeps_failures_distinct(self):
        allowed = "'fixed_theorem' does not depend on any axioms\n"
        unauthorized = "'fixed_theorem' depends on axioms: [sorryAx]\n"
        self.assertEqual('passed', classify_lean_result(0, allowed, DECLARATION)[0])
        self.assertEqual('lean_error', classify_lean_result(1, unauthorized, DECLARATION)[0])
        self.assertEqual('audit_missing', classify_lean_result(0, '', DECLARATION)[0])
        self.assertEqual(
            'unauthorized_axioms',
            classify_lean_result(0, unauthorized, DECLARATION)[0],
        )
        self.assertEqual(
            'timeout',
            classify_lean_result(None, '', DECLARATION, timed_out=True)[0],
        )
        self.assertEqual(
            'resource_exhaustion',
            classify_lean_result(
                None,
                '',
                DECLARATION,
                resource_exhausted=True,
            )[0],
        )
        self.assertEqual(
            'runner_error',
            classify_lean_result(
                None,
                '',
                DECLARATION,
                isolation_error=True,
            )[0],
        )

    def test_statement_hash_mismatch_stops_before_writing(self):
        bad_task = dict(TASK, statement_sha256='0' * 64)
        with tempfile.TemporaryDirectory() as directory:
            result = verify_task_candidate(directory, bad_task, ['rfl'], 'Proof.lean')
            self.assertEqual('source_rejected', result.status)
            self.assertFalse((Path(directory) / 'Proof.lean').exists())

    def test_conflicting_artifact_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'Proof.lean'
            path.write_text('existing user work\n', encoding='utf-8')
            result = verify_task_candidate(directory, TASK, ['rfl'], 'Proof.lean')
            self.assertEqual('source_rejected', result.status)
            self.assertEqual('existing user work\n', path.read_text(encoding='utf-8'))

    def test_mocked_success_records_hashes_and_exact_audit(self):
        process = ProcessResult(
            0,
            "'fixed_theorem' does not depend on any axioms\n",
            0.01,
        )
        with tempfile.TemporaryDirectory() as directory:
            with patch('verification.run_lean', return_value=process):
                result = verify_task_candidate(directory, TASK, ['rfl'], 'Proof.lean')
            self.assertTrue(result.passed)
            self.assertEqual(TASK['statement_sha256'], result.statement_sha256)
            self.assertIsNotNone(result.source_sha256)
            self.assertEqual('passed', result.axiom_audit)


if __name__ == '__main__':
    unittest.main()
