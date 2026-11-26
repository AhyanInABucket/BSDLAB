"""Least-privilege process execution for supervised Lean verification."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import uuid


ISOLATION_VERSION = 'seatbelt-v1'
SANDBOX_EXEC = Path('/usr/bin/sandbox-exec')
PS = Path('/bin/ps')
DEFAULT_MEMORY_LIMIT_MB = 6144
DEFAULT_SESSION_SECONDS = 3600
MINIMUM_FREE_MEMORY_PERCENT = 10
MAX_OUTPUT_BYTES = 16 * 1024 * 1024
MONITOR_INTERVAL_SECONDS = 0.1
TERMINATION_GRACE_SECONDS = 2.0


class ExecutionSecurityError(RuntimeError):
    pass


class SessionBudgetExceeded(ExecutionSecurityError):
    pass


@dataclass(frozen=True)
class ProcessOutcome:
    returncode: int | None
    output: str
    seconds: float
    peak_rss_mb: float
    timed_out: bool = False
    memory_exceeded: bool = False
    session_exceeded: bool = False
    output_exceeded: bool = False
    launch_error: bool = False
    isolation_error: bool = False
    isolation_applied: bool = False
    cleanup_succeeded: bool = True
    forced_cleanup: bool = False


class SessionBudget:
    def __init__(self, total_seconds=DEFAULT_SESSION_SECONDS, clock=time.monotonic):
        if total_seconds <= 0:
            raise ValueError('session budget must be positive')
        self.total_seconds = float(total_seconds)
        self._clock = clock
        self.started = clock()
        self.deadline = self.started + self.total_seconds

    @property
    def elapsed_seconds(self):
        return max(0.0, self._clock() - self.started)

    @property
    def remaining_seconds(self):
        return max(0.0, self.deadline - self._clock())

    def check(self):
        if self.remaining_seconds <= 0:
            raise SessionBudgetExceeded('total research-session budget exhausted')

    def bounded_timeout(self, requested_seconds):
        self.check()
        return max(0.01, min(float(requested_seconds), self.remaining_seconds))


def _free_memory_percent():
    command = shutil.which('memory_pressure')
    if sys.platform != 'darwin' or command is None:
        return None
    try:
        result = subprocess.run(
            [command, '-Q'],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    marker = 'System-wide memory free percentage:'
    for line in result.stdout.splitlines():
        if marker in line:
            try:
                return int(line.split(marker, 1)[1].strip().rstrip('%'))
            except ValueError:
                return None
    return None


def _process_group_rss_mb(process_group_id):
    try:
        result = subprocess.run(
            [str(PS), '-axo', 'pgid=,rss='],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ExecutionSecurityError('process-group RSS monitoring is unavailable') from error
    if result.returncode != 0:
        raise ExecutionSecurityError('process-group RSS monitoring failed')
    total_kb = 0
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] == str(process_group_id):
            try:
                total_kb += int(fields[1])
            except ValueError as error:
                raise ExecutionSecurityError('invalid RSS monitor output') from error
    return float(total_kb) / 1024


def _process_group_exists(process_group_id):
    try:
        os.killpg(process_group_id, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _terminate_process_group(process):
    forced = False
    if _process_group_exists(process.pid):
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    deadline = time.monotonic() + TERMINATION_GRACE_SECONDS
    while _process_group_exists(process.pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    if _process_group_exists(process.pid):
        forced = True
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        process.wait(timeout=TERMINATION_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        forced = True
    return not _process_group_exists(process.pid), forced


def _path_ancestors(path):
    path = Path(path).resolve()
    ancestors = []
    current = path if path.is_dir() else path.parent
    while current != current.parent:
        ancestors.append(current)
        current = current.parent
    return reversed(ancestors)


def _sbpl_string(value):
    return json.dumps(str(Path(value).resolve()))


def build_seatbelt_profile(executable, read_paths, write_directory):
    executable = Path(executable).resolve()
    write_directory = Path(write_directory).resolve()
    resolved_reads = {Path(path).resolve() for path in read_paths}
    resolved_reads.add(executable)
    resolved_reads.add(write_directory)
    metadata_paths = set()
    for path in resolved_reads | {write_directory}:
        metadata_paths.update(_path_ancestors(path))
    lines = [
        '(version 1)',
        '(deny default)',
        '(import "system.sb")',
        '(deny network*)',
        '(allow signal (target self))',
        f'(allow process-exec (literal {_sbpl_string(executable)}))',
    ]
    for path in sorted(metadata_paths, key=lambda item: str(item)):
        lines.append(
            '(allow file-read-metadata file-test-existence '
            f'(literal {_sbpl_string(path)}))'
        )
    for path in sorted(resolved_reads, key=lambda item: str(item)):
        filter_name = 'subpath' if path.is_dir() else 'literal'
        lines.append(
            '(allow file-read* file-test-existence '
            f'({filter_name} {_sbpl_string(path)}))'
        )
    lines.extend([
        '(allow file-map-executable '
        f'(literal {_sbpl_string(executable)}))',
        '(allow file-write* '
        f'(subpath {_sbpl_string(write_directory)}))',
    ])
    return '\n'.join(lines) + '\n'


def _read_limited(path):
    path = Path(path)
    if not path.exists():
        return ''
    size = path.stat().st_size
    with path.open('rb') as handle:
        if size > MAX_OUTPUT_BYTES:
            handle.seek(size - MAX_OUTPUT_BYTES)
        content = handle.read(MAX_OUTPUT_BYTES)
    text = content.decode('utf-8', errors='replace')
    if size > MAX_OUTPUT_BYTES:
        return '[earlier output removed after security limit]\n' + text
    return text


def _remove_security_files(paths, directory):
    for path in paths:
        try:
            Path(path).unlink()
        except FileNotFoundError:
            pass
    try:
        Path(directory).rmdir()
    except OSError:
        pass


def run_isolated_process(
    command,
    *,
    cwd,
    read_paths,
    write_directory,
    timeout_seconds,
    memory_limit_mb,
    session_budget=None,
    environment=None,
):
    if sys.platform != 'darwin' or not SANDBOX_EXEC.is_file():
        raise ExecutionSecurityError('macOS Seatbelt sandbox-exec is unavailable')
    if not PS.is_file():
        raise ExecutionSecurityError('required process-group RSS monitor is unavailable')
    if not command or not Path(command[0]).is_absolute():
        raise ExecutionSecurityError('isolated commands require an absolute executable path')
    executable = Path(command[0]).resolve()
    if not executable.is_file():
        raise ExecutionSecurityError('isolated executable does not exist')
    if timeout_seconds <= 0 or memory_limit_mb <= 0:
        raise ValueError('attempt timeout and memory limit must be positive')
    write_directory = Path(write_directory).resolve()
    cwd = Path(cwd).resolve()
    write_directory.mkdir(parents=True, exist_ok=True)
    try:
        cwd.relative_to(write_directory)
    except ValueError as error:
        raise ExecutionSecurityError('isolated working directory must be writable storage') from error
    initial_free = _free_memory_percent()
    if initial_free is not None and initial_free < MINIMUM_FREE_MEMORY_PERCENT:
        raise ExecutionSecurityError(
            f'system memory pressure is excessive ({initial_free}% free)'
        )
    effective_timeout = float(timeout_seconds)
    if session_budget is not None:
        effective_timeout = session_budget.bounded_timeout(effective_timeout)
    security_directory = write_directory / '.execution-security'
    security_directory.mkdir(parents=True, exist_ok=True)
    identifier = uuid.uuid4().hex
    profile_path = security_directory / f'{identifier}.sb'
    stdout_path = security_directory / f'{identifier}.stdout'
    stderr_path = security_directory / f'{identifier}.stderr'
    profile_path.write_text(
        build_seatbelt_profile(executable, read_paths, write_directory),
        encoding='utf-8',
    )
    process = None
    started = time.monotonic()
    peak_rss_mb = 0.0
    timed_out = False
    memory_exceeded = False
    session_exceeded = False
    output_exceeded = False
    cleanup_succeeded = True
    forced_cleanup = False
    launch_error = False
    try:
        with stdout_path.open('wb') as stdout_file, stderr_path.open('wb') as stderr_file:
            try:
                process = subprocess.Popen(
                    [str(SANDBOX_EXEC), '-f', str(profile_path), *map(str, command)],
                    cwd=cwd,
                    stdin=subprocess.DEVNULL,
                    stdout=stdout_file,
                    stderr=stderr_file,
                    env=dict(environment or {}),
                    start_new_session=True,
                )
            except OSError:
                launch_error = True
                raise
            try:
                while process.poll() is None:
                    elapsed = time.monotonic() - started
                    peak_rss_mb = max(peak_rss_mb, _process_group_rss_mb(process.pid))
                    if peak_rss_mb > memory_limit_mb:
                        memory_exceeded = True
                        break
                    if stdout_path.stat().st_size + stderr_path.stat().st_size > MAX_OUTPUT_BYTES:
                        output_exceeded = True
                        break
                    if session_budget is not None and session_budget.remaining_seconds <= 0:
                        session_exceeded = True
                        break
                    if elapsed >= effective_timeout:
                        timed_out = True
                        break
                    time.sleep(MONITOR_INTERVAL_SECONDS)
            except BaseException:
                cleanup_succeeded, forced_cleanup = _terminate_process_group(process)
                raise
            if process.poll() is None:
                cleanup_succeeded, forced_cleanup = _terminate_process_group(process)
            else:
                process.wait()
                if _process_group_exists(process.pid):
                    cleanup_succeeded, forced_cleanup = _terminate_process_group(process)
    except OSError as error:
        output = f'{type(error).__name__}: {error}'
        _remove_security_files(
            (profile_path, stdout_path, stderr_path),
            security_directory,
        )
        return ProcessOutcome(
            None,
            output,
            round(time.monotonic() - started, 3),
            peak_rss_mb,
            launch_error=True,
            cleanup_succeeded=cleanup_succeeded,
            forced_cleanup=forced_cleanup,
        )
    except BaseException:
        _remove_security_files(
            (profile_path, stdout_path, stderr_path),
            security_directory,
        )
        raise
    finally:
        if process is not None and process.poll() is None:
            cleanup_succeeded, forced = _terminate_process_group(process)
            forced_cleanup = forced_cleanup or forced
    output = _read_limited(stdout_path) + _read_limited(stderr_path)
    returncode = None if process is None else process.returncode
    isolation_error = (
        returncode in range(64, 79)
        and ('sandbox-exec:' in output or 'sandbox_apply:' in output)
    )
    _remove_security_files(
        (profile_path, stdout_path, stderr_path),
        security_directory,
    )
    return ProcessOutcome(
        returncode,
        output,
        round(time.monotonic() - started, 3),
        round(peak_rss_mb, 3),
        timed_out=timed_out,
        memory_exceeded=memory_exceeded,
        session_exceeded=session_exceeded,
        output_exceeded=output_exceeded,
        launch_error=launch_error,
        isolation_error=isolation_error,
        isolation_applied=not isolation_error and not launch_error,
        cleanup_succeeded=cleanup_succeeded,
        forced_cleanup=forced_cleanup,
    )


def _trusted_command(root, *arguments):
    try:
        result = subprocess.run(
            list(arguments),
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ExecutionSecurityError('unable to resolve the pinned Lean environment') from error
    if result.returncode != 0:
        raise ExecutionSecurityError('pinned Lean environment resolution failed')
    return result.stdout.strip()


def resolve_lean_environment(root):
    root = Path(root).resolve()
    lean_output = _trusted_command(root, 'lake', 'env', 'which', 'lean')
    lean_executable = Path(lean_output).resolve()
    lean_path_text = _trusted_command(root, 'lake', 'env', 'printenv', 'LEAN_PATH')
    configured_paths = tuple(
        Path(item).resolve() for item in lean_path_text.split(os.pathsep) if item
    )
    lean_paths = tuple(path for path in configured_paths if path.is_dir())
    toolchain_root = lean_executable.parent.parent
    project_build_root = (root / '.lake').resolve()
    if not lean_executable.is_file() or not lean_paths:
        raise ExecutionSecurityError('pinned Lean executable or import path is missing')
    for path in configured_paths:
        if not (
            path == toolchain_root
            or toolchain_root in path.parents
            or path == project_build_root
            or project_build_root in path.parents
        ):
            raise ExecutionSecurityError('Lean import path escapes approved dependencies')
    return lean_executable, lean_paths, toolchain_root


def run_isolated_lean(
    root,
    source_path,
    *,
    write_directory,
    timeout_seconds,
    memory_limit_mb=DEFAULT_MEMORY_LIMIT_MB,
    session_budget=None,
):
    root = Path(root).resolve()
    source_path = Path(source_path).resolve()
    write_directory = Path(write_directory).resolve()
    try:
        source_path.relative_to(root)
        write_directory.relative_to(root / '.bsd-lab')
    except ValueError as error:
        raise ExecutionSecurityError(
            'isolated Lean execution requires project source and ignored experiment storage'
        ) from error
    lean_executable, lean_paths, toolchain_root = resolve_lean_environment(root)
    home = write_directory / '.isolated-home'
    temporary = write_directory / '.isolated-tmp'
    home.mkdir(parents=True, exist_ok=True)
    temporary.mkdir(parents=True, exist_ok=True)
    environment = {
        'HOME': str(home),
        'TMPDIR': str(temporary) + '/',
        'PATH': os.pathsep.join((str(lean_executable.parent), '/usr/bin', '/bin')),
        'LEAN_PATH': os.pathsep.join(map(str, lean_paths)),
        'LANG': 'en_US.UTF-8',
    }
    return run_isolated_process(
        [str(lean_executable), str(source_path)],
        cwd=write_directory,
        read_paths=(*lean_paths, toolchain_root, source_path),
        write_directory=write_directory,
        timeout_seconds=timeout_seconds,
        memory_limit_mb=memory_limit_mb,
        session_budget=session_budget,
        environment=environment,
    )


def verify_isolation_available(write_directory):
    write_directory = Path(write_directory).resolve()
    outcome = run_isolated_process(
        ['/usr/bin/true'],
        cwd=write_directory,
        read_paths=('/usr/bin/true',),
        write_directory=write_directory,
        timeout_seconds=5,
        memory_limit_mb=128,
        environment={'PATH': '/usr/bin:/bin', 'HOME': str(write_directory)},
    )
    if outcome.returncode != 0 or not outcome.isolation_applied or not outcome.cleanup_succeeded:
        raise ExecutionSecurityError('macOS Seatbelt preflight failed')
    return outcome
