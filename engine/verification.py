"""Shared trusted-template Lean verification for BSD Lab.

This module never accepts raw model-generated Lean. Callers must supply fixed
developer-authored statements and proof steps from an approved local catalog.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import signal
import subprocess
import time

from execution_security import (
    DEFAULT_MEMORY_LIMIT_MB,
    ExecutionSecurityError,
    run_isolated_lean,
)


VERIFIER_VERSION = '1.0-isolated'
ALLOWED_AXIOMS = frozenset({'propext', 'Classical.choice', 'Quot.sound'})
TRUSTED_IMPORTS = frozenset({'Mathlib'})
DECLARATION_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\Z')
FORBIDDEN_TOKEN_RE = re.compile(
    r'\b(?:sorry|admit|axiom|unsafe|run_tac|elab|macro|set_option)\b'
)


@dataclass(frozen=True)
class AxiomAudit:
    status: str
    axioms: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProcessResult:
    returncode: int | None
    output: str
    seconds: float
    timed_out: bool = False
    launch_error: bool = False
    memory_exceeded: bool = False
    session_exceeded: bool = False
    output_exceeded: bool = False
    isolation_error: bool = False
    isolation_applied: bool = False
    peak_rss_mb: float = 0.0
    memory_limit_mb: float | None = None
    cleanup_succeeded: bool = True


@dataclass(frozen=True)
class VerificationResult:
    status: str
    output: str
    file: str
    declaration: str
    source_sha256: str | None
    statement_sha256: str | None
    returncode: int | None
    axioms: tuple[str, ...]
    axiom_audit: str
    verification_seconds: float
    isolation_applied: bool = False
    peak_rss_mb: float = 0.0
    memory_limit_mb: float | None = None
    cleanup_succeeded: bool = True

    @property
    def passed(self):
        return self.status == 'passed'

    @property
    def public_status(self):
        return 'passed' if self.passed else 'failed'

    def event_fields(self):
        fields = {
            'file': self.file,
            'declaration': self.declaration,
            'status': self.public_status,
            'verification_status': self.status,
            'output': self.output,
            'source_sha256': self.source_sha256,
            'lean_returncode': self.returncode,
            'axioms': list(self.axioms),
            'axiom_audit': self.axiom_audit,
            'verification_seconds': self.verification_seconds,
            'verifier_version': VERIFIER_VERSION,
            'isolation_applied': self.isolation_applied,
            'peak_rss_mb': self.peak_rss_mb,
            'memory_limit_mb': self.memory_limit_mb,
            'cleanup_succeeded': self.cleanup_succeeded,
        }
        if self.statement_sha256 is not None:
            fields['statement_sha256'] = self.statement_sha256
        return fields


class CandidateRejected(ValueError):
    pass


def sha256_text(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _validate_declaration(declaration):
    if not isinstance(declaration, str) or not DECLARATION_RE.fullmatch(declaration):
        raise CandidateRejected('Invalid declaration name.')


def _validate_candidate(declaration, statement, proof_steps, imports):
    _validate_declaration(declaration)
    if not isinstance(statement, str):
        raise CandidateRejected('Statement must be text.')
    match = re.match(r'\s*theorem\s+([A-Za-z_][A-Za-z0-9_]*)\b', statement)
    if match is None or match.group(1) != declaration:
        raise CandidateRejected('The fixed statement does not declare the expected theorem.')
    if FORBIDDEN_TOKEN_RE.search(statement):
        raise CandidateRejected('The fixed statement contains a forbidden Lean command.')
    if ':=' in statement or '#' in statement:
        raise CandidateRejected('The fixed statement must not contain a proof or command.')
    if not isinstance(proof_steps, (list, tuple)) or not proof_steps:
        raise CandidateRejected('At least one approved proof step is required.')
    for step in proof_steps:
        if not isinstance(step, str) or not step.strip():
            raise CandidateRejected('Proof steps must be nonempty text.')
        if '\n' in step or '\r' in step:
            raise CandidateRejected('Multiline proof steps are not allowed.')
        if FORBIDDEN_TOKEN_RE.search(step):
            raise CandidateRejected('A proof step contains a forbidden Lean command.')
    if not isinstance(imports, (list, tuple)) or not imports:
        raise CandidateRejected('At least one trusted import is required.')
    if any(item not in TRUSTED_IMPORTS for item in imports):
        raise CandidateRejected('Candidate requested an untrusted import.')


def render_candidate(declaration, statement, proof_steps, imports=('Mathlib',)):
    _validate_candidate(declaration, statement, proof_steps, imports)
    import_block = ''.join(f'import {item}\n' for item in imports)
    proof = '\n'.join(f'  {step}' for step in proof_steps)
    return f'{import_block}\n{statement} := by\n{proof}\n\n#print axioms {declaration}\n'


def parse_axiom_audit(output, declaration, allowed_axioms=ALLOWED_AXIOMS):
    _validate_declaration(declaration)
    quoted = re.escape("'" + declaration + "'")
    depends = re.findall(
        r'^' + quoted + r' depends on axioms: \[(.*?)\]\s*$',
        output,
        re.MULTILINE | re.DOTALL,
    )
    none = re.findall(
        r'^' + quoted + r' does not depend on any axioms\s*$', output, re.MULTILINE
    )
    if len(depends) + len(none) == 0:
        return AxiomAudit('missing')
    if len(depends) + len(none) != 1:
        return AxiomAudit('ambiguous')
    if none:
        return AxiomAudit('passed', ())
    axioms = tuple(sorted({item.strip() for item in depends[0].split(',') if item.strip()}))
    if set(axioms) <= set(allowed_axioms):
        return AxiomAudit('passed', axioms)
    return AxiomAudit('unauthorized', axioms)


def classify_lean_result(
    returncode,
    output,
    declaration,
    timed_out=False,
    launch_error=False,
    resource_exhausted=False,
    isolation_error=False,
    cleanup_failed=False,
):
    audit = parse_axiom_audit(output, declaration)
    if timed_out:
        return 'timeout', audit
    if resource_exhausted:
        return 'resource_exhaustion', audit
    if launch_error or isolation_error or cleanup_failed:
        return 'runner_error', audit
    if returncode != 0:
        return 'lean_error', audit
    if audit.status == 'missing':
        return 'audit_missing', audit
    if audit.status == 'ambiguous':
        return 'audit_ambiguous', audit
    if audit.status == 'unauthorized':
        return 'unauthorized_axioms', audit
    return 'passed', audit


def _redact_output(output, root):
    return output.replace(str(root.resolve()), '<project>').replace(str(Path.home()), '<home>')


def _terminate_process_group(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        return process.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        return process.communicate()


def run_lean(
    root,
    relative_path,
    timeout_seconds=180,
    *,
    require_isolation=False,
    experiment_directory=None,
    memory_limit_mb=DEFAULT_MEMORY_LIMIT_MB,
    session_budget=None,
):
    root = Path(root).resolve()
    relative_path = Path(relative_path)
    if require_isolation:
        if experiment_directory is None:
            return ProcessResult(
                None,
                'Isolated verification requires dedicated experiment storage.',
                0.0,
                launch_error=True,
                isolation_error=True,
                memory_limit_mb=memory_limit_mb,
            )
        try:
            outcome = run_isolated_lean(
                root,
                root / relative_path,
                write_directory=experiment_directory,
                timeout_seconds=timeout_seconds,
                memory_limit_mb=memory_limit_mb,
                session_budget=session_budget,
            )
        except ExecutionSecurityError as error:
            return ProcessResult(
                None,
                _redact_output(f'{type(error).__name__}: {error}', root),
                0.0,
                launch_error=True,
                isolation_error=True,
                memory_limit_mb=memory_limit_mb,
            )
        suffix = []
        if outcome.memory_exceeded:
            suffix.append('Lean verification exceeded its process-group memory limit.')
        if outcome.session_exceeded:
            suffix.append('Lean verification exhausted the total research-session budget.')
        if outcome.output_exceeded:
            suffix.append('Lean verification exceeded its output limit.')
        if not outcome.cleanup_succeeded:
            suffix.append('Lean process-group cleanup could not be confirmed.')
        output = outcome.output
        if suffix:
            output += ('\n' if output else '') + '\n'.join(suffix)
        return ProcessResult(
            outcome.returncode,
            _redact_output(output, root),
            outcome.seconds,
            timed_out=outcome.timed_out,
            launch_error=outcome.launch_error,
            memory_exceeded=outcome.memory_exceeded,
            session_exceeded=outcome.session_exceeded,
            output_exceeded=outcome.output_exceeded,
            isolation_error=outcome.isolation_error,
            isolation_applied=outcome.isolation_applied,
            peak_rss_mb=outcome.peak_rss_mb,
            memory_limit_mb=memory_limit_mb,
            cleanup_succeeded=outcome.cleanup_succeeded,
        )
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            ['lake', 'env', 'lean', str(relative_path)],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as error:
        return ProcessResult(
            None,
            _redact_output(f'{type(error).__name__}: {error}', root),
            round(time.monotonic() - started, 2),
            launch_error=True,
        )
    try:
        stdout, stderr = process.communicate(timeout=timeout_seconds)
        return ProcessResult(
            process.returncode,
            _redact_output(stdout + stderr, root),
            round(time.monotonic() - started, 2),
        )
    except subprocess.TimeoutExpired:
        stdout, stderr = _terminate_process_group(process)
        output = (stdout or '') + (stderr or '') + '\nLean verification timed out.'
        return ProcessResult(
            process.returncode,
            _redact_output(output, root),
            round(time.monotonic() - started, 2),
            timed_out=True,
        )


def _project_path(root, relative_path):
    root = Path(root).resolve()
    relative = Path(relative_path)
    if relative.is_absolute() or relative.suffix != '.lean':
        raise CandidateRejected('Candidate path must be a relative Lean file.')
    path = (root / relative).resolve()
    try:
        path.relative_to(root)
    except ValueError as error:
        raise CandidateRejected('Candidate path escapes the project root.') from error
    return root, relative, path


def _write_candidate(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_text(encoding='utf-8') != source:
            raise CandidateRejected('Refusing to overwrite a conflicting proof artifact.')
        return
    try:
        with path.open('x', encoding='utf-8') as handle:
            handle.write(source)
    except FileExistsError:
        if path.read_text(encoding='utf-8') != source:
            raise CandidateRejected('Refusing to overwrite a conflicting proof artifact.')


def _rejected_result(relative_path, declaration, statement_hash, message, status='source_rejected'):
    return VerificationResult(
        status=status,
        output=message,
        file=str(relative_path),
        declaration=declaration,
        source_sha256=None,
        statement_sha256=statement_hash,
        returncode=None,
        axioms=(),
        axiom_audit='not_run',
        verification_seconds=0.0,
    )


def verify_task_candidate(
    root,
    task,
    proof_steps,
    relative_path,
    timeout_seconds=180,
    *,
    require_isolation=False,
    experiment_directory=None,
    memory_limit_mb=DEFAULT_MEMORY_LIMIT_MB,
    session_budget=None,
):
    declaration = task.get('name', '')
    statement = task.get('statement', '')
    expected_hash = task.get('statement_sha256')
    actual_hash = sha256_text(statement) if isinstance(statement, str) else None
    if expected_hash != actual_hash:
        return _rejected_result(
            relative_path, declaration, actual_hash, 'Fixed statement hash does not match task metadata.'
        )
    try:
        source = render_candidate(
            declaration,
            statement,
            proof_steps,
            imports=task.get('imports', ('Mathlib',)),
        )
        root, relative, path = _project_path(root, relative_path)
        _write_candidate(path, source)
    except CandidateRejected as error:
        return _rejected_result(relative_path, declaration, actual_hash, str(error))
    process = run_lean(
        root,
        relative,
        timeout_seconds=timeout_seconds,
        require_isolation=require_isolation,
        experiment_directory=experiment_directory,
        memory_limit_mb=memory_limit_mb,
        session_budget=session_budget,
    )
    status, audit = classify_lean_result(
        process.returncode,
        process.output,
        declaration,
        timed_out=process.timed_out,
        launch_error=process.launch_error,
        resource_exhausted=(
            process.memory_exceeded or process.session_exceeded or process.output_exceeded
        ),
        isolation_error=process.isolation_error,
        cleanup_failed=not process.cleanup_succeeded,
    )
    return VerificationResult(
        status=status,
        output=process.output,
        file=str(relative),
        declaration=declaration,
        source_sha256=sha256_text(source),
        statement_sha256=actual_hash,
        returncode=process.returncode,
        axioms=audit.axioms,
        axiom_audit=audit.status,
        verification_seconds=process.seconds,
        isolation_applied=process.isolation_applied,
        peak_rss_mb=process.peak_rss_mb,
        memory_limit_mb=process.memory_limit_mb,
        cleanup_succeeded=process.cleanup_succeeded,
    )


def verify_existing_file(
    root,
    relative_path,
    declarations,
    timeout_seconds=180,
    *,
    require_isolation=False,
    experiment_directory=None,
    memory_limit_mb=DEFAULT_MEMORY_LIMIT_MB,
    session_budget=None,
):
    declaration_label = ','.join(declarations)
    try:
        if not declarations:
            raise CandidateRejected('At least one declaration must be audited.')
        for declaration in declarations:
            _validate_declaration(declaration)
        root, relative, path = _project_path(root, relative_path)
        source = path.read_text(encoding='utf-8')
        if re.search(r'\b(?:sorry|admit)\b', source):
            raise CandidateRejected('Existing proof file contains a forbidden proof placeholder.')
        for declaration in declarations:
            if f'#print axioms {declaration}' not in source:
                raise CandidateRejected(f'Missing axiom audit command for {declaration}.')
    except (CandidateRejected, OSError) as error:
        return _rejected_result(relative_path, declaration_label, None, str(error))
    process = run_lean(
        root,
        relative,
        timeout_seconds=timeout_seconds,
        require_isolation=require_isolation,
        experiment_directory=experiment_directory,
        memory_limit_mb=memory_limit_mb,
        session_budget=session_budget,
    )
    audits = [parse_axiom_audit(process.output, declaration) for declaration in declarations]
    if process.timed_out:
        status = 'timeout'
    elif process.memory_exceeded or process.session_exceeded or process.output_exceeded:
        status = 'resource_exhaustion'
    elif process.launch_error or process.isolation_error or not process.cleanup_succeeded:
        status = 'runner_error'
    elif process.returncode != 0:
        status = 'lean_error'
    elif any(audit.status == 'missing' for audit in audits):
        status = 'audit_missing'
    elif any(audit.status == 'ambiguous' for audit in audits):
        status = 'audit_ambiguous'
    elif any(audit.status == 'unauthorized' for audit in audits):
        status = 'unauthorized_axioms'
    else:
        status = 'passed'
    axioms = tuple(sorted({axiom for audit in audits for axiom in audit.axioms}))
    audit_status = 'passed' if audits and all(audit.status == 'passed' for audit in audits) else status
    return VerificationResult(
        status=status,
        output=process.output,
        file=str(relative),
        declaration=declaration_label,
        source_sha256=sha256_text(source),
        statement_sha256=None,
        returncode=process.returncode,
        axioms=axioms,
        axiom_audit=audit_status,
        verification_seconds=process.seconds,
        isolation_applied=process.isolation_applied,
        peak_rss_mb=process.peak_rss_mb,
        memory_limit_mb=process.memory_limit_mb,
        cleanup_succeeded=process.cleanup_succeeded,
    )
