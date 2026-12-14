"""Self-contained execution engine.

This module must only import the Python standard library. kabosu uses it
directly, and ``kabosu export rime`` copies this exact file next to the
generated bridge scripts so that exported Rime projects run the same code
without kabosu installed.

It implements:

* process launch with CPU time, wall time, memory and output limits
* batch runs
* live interactive runs (solution <-> interactor) with a transcript log
* DOMjudge-style multi-pass runs (``nextpass.in``)
* yukicoder-style multi-process communication runs (manager FD 0/1/3/4)
* run-twice runs (two stages, each batch or interactive)
* checker / interactor / manager calling conventions ("protocols")

Results are plain dataclasses whose fields are JSON-serialisable.
"""

from __future__ import annotations

import dataclasses
import fcntl
import json
import math
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Any

try:  # pragma: no cover - resource is POSIX only
    import resource
except ImportError:  # pragma: no cover
    resource = None  # type: ignore[assignment]

ENGINE_VERSION = "1"

# Normalised verdicts.
AC = "AC"
WA = "WA"
PE = "PE"
TLE = "TLE"
MLE = "MLE"
RE = "RE"
OLE = "OLE"
QLE = "QLE"
JUDGE_ERROR = "JUDGE_ERROR"
VERDICTS = (AC, WA, PE, TLE, MLE, RE, OLE, QLE, JUDGE_ERROR)


@dataclass
class Limits:
    """Resource limits for one process. ``None`` means "not limited"."""

    time_s: float | None = None
    wall_s: float | None = None
    memory_bytes: int | None = None
    output_bytes: int | None = None

    def effective_wall(self) -> float | None:
        if self.wall_s is not None:
            return self.wall_s
        if self.time_s is not None:
            return max(self.time_s * 2.0, self.time_s + 1.0)
        return None


@dataclass
class ProcResult:
    """Raw facts about one finished process."""

    argv: list[str]
    exit_code: int | None = None
    signal: int | None = None
    cpu_s: float | None = None
    wall_s: float | None = None
    max_rss_bytes: int | None = None
    wall_timeout: bool = False
    cpu_exceeded: bool = False
    memory_exceeded: bool = False
    output_exceeded: bool = False
    launch_error: str | None = None
    stderr_path: str | None = None

    @property
    def ok(self) -> bool:
        return self.launch_error is None and self.exit_code == 0 and self.signal is None


@dataclass
class Outcome:
    """Normalised result of judging one test case (or one stage of it)."""

    verdict: str
    message: str = ""
    score: str | None = None
    processes: dict[str, ProcResult] = field(default_factory=dict)
    passes: list[dict[str, Any]] = field(default_factory=list)
    raw_judge_exit: int | None = None

    def to_json(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _limits_preexec(limits: Limits) -> Any:
    """Build a minimal preexec function that only calls setrlimit."""
    if resource is None:
        return None
    settings: list[tuple[int, int]] = []
    if limits.time_s is not None:
        cpu = int(math.ceil(limits.time_s)) + 1
        settings.append((resource.RLIMIT_CPU, cpu))
    if limits.memory_bytes is not None:
        settings.append((resource.RLIMIT_DATA, limits.memory_bytes))
        settings.append((resource.RLIMIT_STACK, limits.memory_bytes))
    if limits.output_bytes is not None:
        settings.append((resource.RLIMIT_FSIZE, limits.output_bytes))
    settings.append((resource.RLIMIT_CORE, 0))
    if not settings:
        return None

    def apply() -> None:  # runs in the child between fork and exec
        for which, value in settings:
            try:
                _soft, hard = resource.getrlimit(which)
                if hard != resource.RLIM_INFINITY:
                    value = min(value, hard)
                    new_hard = hard
                elif which == resource.RLIMIT_CPU:
                    new_hard = value + 1  # SIGKILL one second after SIGXCPU
                else:
                    new_hard = value
                resource.setrlimit(which, (value, new_hard))
            except (ValueError, OSError):
                pass

    return apply


_ACTIVE: set[Any] = set()  # objects with a kill() method
_ACTIVE_LOCK = threading.Lock()


def kill_all() -> None:
    """Kill every process group started by this module (for signal handlers)."""
    with _ACTIVE_LOCK:
        procs = list(_ACTIVE)
    for p in procs:
        p.kill()


class Process:
    """A launched child process with rusage collection and group kill."""

    def __init__(
        self,
        argv: list[str],
        *,
        cwd: str | None,
        stdin: Any,
        stdout: Any,
        stderr: Any,
        limits: Limits,
        env: dict[str, str] | None = None,
        pass_fds: tuple[int, ...] = (),
    ) -> None:
        self.argv = list(argv)
        self.limits = limits
        self.result = ProcResult(argv=list(argv))
        self._done = threading.Event()
        self._start = time.monotonic()
        self.popen: subprocess.Popen[bytes] | None = None
        try:
            self.popen = subprocess.Popen(
                self.argv,
                cwd=cwd,
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                env=env,
                pass_fds=pass_fds,
                close_fds=True,
                start_new_session=True,
                preexec_fn=_limits_preexec(limits),
            )
        except OSError as exc:
            self.result.launch_error = f"{type(exc).__name__}: {exc}"
            self._done.set()
            return
        with _ACTIVE_LOCK:
            _ACTIVE.add(self)
        self._waiter = threading.Thread(target=self._wait, daemon=True)
        self._waiter.start()

    def _wait(self) -> None:
        assert self.popen is not None
        pid = self.popen.pid
        try:
            _, status, usage = os.wait4(pid, 0)
        except ChildProcessError:  # pragma: no cover - defensive
            self._done.set()
            return
        end = time.monotonic()
        self.popen.returncode = os.waitstatus_to_exitcode(status)
        res = self.result
        res.wall_s = end - self._start
        res.cpu_s = usage.ru_utime + usage.ru_stime
        res.max_rss_bytes = int(usage.ru_maxrss) * 1024  # Linux reports KiB
        if os.WIFSIGNALED(status):
            res.signal = os.WTERMSIG(status)
        else:
            res.exit_code = os.WEXITSTATUS(status)
        lim = self.limits
        if lim.time_s is not None and res.cpu_s > lim.time_s:
            res.cpu_exceeded = True
        if res.signal == signal.SIGXCPU:
            res.cpu_exceeded = True
        if res.signal == signal.SIGXFSZ:
            res.output_exceeded = True
        if lim.memory_bytes is not None and res.max_rss_bytes > lim.memory_bytes:
            res.memory_exceeded = True
        # Clean up any grandchildren left in the session.
        _kill_group(pid)
        with _ACTIVE_LOCK:
            _ACTIVE.discard(self)
        self._done.set()

    def wait(self, timeout: float | None) -> bool:
        return self._done.wait(timeout)

    def kill(self) -> None:
        if self.popen is not None and not self._done.is_set():
            _kill_group(self.popen.pid)

    def finish(self, deadline: float | None) -> ProcResult:
        """Wait until ``deadline`` (monotonic). Kill on wall timeout."""
        remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
        if not self.wait(remaining):
            self.result.wall_timeout = True
            self.kill()
            self.wait(None)
        return self.result


class _Group:
    """Process group handle registered for :func:`kill_all`."""

    def __init__(self, pid: int) -> None:
        self.pid = pid

    def kill(self) -> None:
        _kill_group(self.pid)


def _kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def classify(res: ProcResult, limits: Limits, stderr_tail: bytes = b"") -> str:
    """Map raw process facts to a run verdict (AC means "ran fine")."""
    if res.launch_error is not None:
        return RE
    if res.wall_timeout or res.cpu_exceeded:
        return TLE
    if res.output_exceeded:
        return OLE
    if res.memory_exceeded:
        return MLE
    if res.ok:
        return AC
    if limits.memory_bytes is not None:
        near = res.max_rss_bytes is not None and res.max_rss_bytes >= 0.9 * limits.memory_bytes
        oom_text = b"bad_alloc" in stderr_tail or b"MemoryError" in stderr_tail
        if near or oom_text:
            return MLE
    return RE


def _tail(path: str | None, size: int = 4096) -> bytes:
    if not path or not os.path.exists(path):
        return b""
    with open(path, "rb") as f:
        try:
            f.seek(-size, os.SEEK_END)
        except OSError:
            f.seek(0)
        return f.read()


def _deadline(limits: Limits) -> float | None:
    wall = limits.effective_wall()
    return None if wall is None else time.monotonic() + wall


# ---------------------------------------------------------------------------
# Batch
# ---------------------------------------------------------------------------


def run_batch(
    argv: list[str],
    *,
    cwd: str,
    input_path: str | None,
    output_path: str,
    stderr_path: str,
    limits: Limits,
    env: dict[str, str] | None = None,
) -> tuple[str, ProcResult]:
    """Run a program with stdin/stdout redirected to files."""
    stdin = open(input_path, "rb") if input_path else subprocess.DEVNULL
    try:
        with open(output_path, "wb") as out, open(stderr_path, "wb") as err:
            proc = Process(argv, cwd=cwd, stdin=stdin, stdout=out, stderr=err,
                           limits=limits, env=env)
            res = proc.finish(_deadline(limits))
    finally:
        if input_path:
            stdin.close()  # type: ignore[union-attr]
    res.stderr_path = stderr_path
    if limits.output_bytes is not None:
        size = os.path.getsize(output_path)
        # Some runtimes (e.g. CPython) ignore SIGXFSZ and fail with EFBIG
        # instead, leaving exactly ``output_bytes`` bytes behind.
        if size > limits.output_bytes or (size >= limits.output_bytes and not res.ok):
            res.output_exceeded = True
    return classify(res, limits, _tail(stderr_path)), res


# ---------------------------------------------------------------------------
# Pipe proxy with transcript
# ---------------------------------------------------------------------------


class Transcript:
    """Thread-safe JSON-lines transcript of proxied traffic."""

    def __init__(self, path: str | None, case_id: str = "") -> None:
        self._lock = threading.Lock()
        self._file = open(path, "w", encoding="utf-8") if path else None
        self._start = time.monotonic()
        self.case_id = case_id

    def record(self, direction: str, data: bytes) -> None:
        if self._file is None:
            return
        entry = {
            "t": round(time.monotonic() - self._start, 6),
            "case": self.case_id,
            "dir": direction,
            "bytes": len(data),
            "data": data[:4096].decode("utf-8", errors="backslashreplace"),
        }
        with self._lock:
            self._file.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def close(self) -> None:
        if self._file is not None:
            self._file.close()


def _proxy(src: int, dst: int, direction: str, log: Transcript, counter: list[int],
           limit: int | None) -> threading.Thread:
    """Copy bytes from fd ``src`` to fd ``dst`` until EOF; never blocks the writer side."""

    def loop() -> None:
        dst_open = True
        try:
            while True:
                try:
                    chunk = os.read(src, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                counter[0] += len(chunk)
                log.record(direction, chunk)
                if limit is not None and counter[0] > limit:
                    # Output limit exceeded: stop forwarding, keep draining.
                    if dst_open:
                        os.close(dst)
                        dst_open = False
                    continue
                if dst_open:
                    try:
                        view = memoryview(chunk)
                        while view:
                            n = os.write(dst, view)
                            view = view[n:]
                    except (BrokenPipeError, OSError):
                        os.close(dst)
                        dst_open = False
        finally:
            if dst_open:
                try:
                    os.close(dst)
                except OSError:
                    pass
            os.close(src)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


# ---------------------------------------------------------------------------
# Protocols: checkers, interactors, managers
# ---------------------------------------------------------------------------

TESTLIB_CODES = {0: AC, 1: WA, 2: PE, 3: JUDGE_ERROR, 4: WA, 7: AC, 8: PE}


def protocol_checker_argv(protocol: str, base: list[str], input_path: str, output_path: str,
                          answer_path: str, feedback_dir: str, source_path: str = "",
                          score_path: str = "") -> tuple[list[str], str | None]:
    """Return (argv, stdin_path) for an output checker of ``protocol``."""
    if protocol == "rime-checker":
        return base + ["--infile", input_path, "--difffile", answer_path,
                       "--outfile", output_path], None
    if protocol == "testlib-checker":
        return base + [input_path, output_path, answer_path], None
    if protocol == "domjudge-validator-v9":
        return base + [input_path, answer_path, feedback_dir], output_path
    if protocol == "yukicoder-judge":
        return base + [input_path, answer_path, source_path, score_path], output_path
    raise ValueError(f"unknown checker protocol: {protocol}")


def protocol_verdict(protocol: str, res: ProcResult) -> tuple[str, str]:
    """Map a checker/interactor/manager process result to (verdict, note)."""
    if res.launch_error:
        return JUDGE_ERROR, res.launch_error
    if res.signal is not None:
        return JUDGE_ERROR, f"judge program killed by signal {res.signal}"
    if res.wall_timeout:
        return JUDGE_ERROR, "judge program exceeded its wall time"
    code = res.exit_code
    if protocol == "rime-checker":
        return (AC, "") if code == 0 else (WA, f"exit {code}")
    if protocol in ("testlib-checker", "testlib-interactor"):
        if code in TESTLIB_CODES:
            return TESTLIB_CODES[code], f"testlib exit {code}"
        return JUDGE_ERROR, f"unknown testlib exit code {code}"
    if protocol in ("domjudge-validator-v9",):
        if code == 42:
            return AC, ""
        if code == 43:
            return WA, ""
        return JUDGE_ERROR, f"validator exit {code} (expected 42 or 43)"
    if protocol in ("yukicoder-judge", "yukicoder-reactive", "yukicoder-communication"):
        if code == 0:
            return AC, ""
        if code == 100:
            return QLE, "exit 100"
        return WA, f"exit {code}"
    if protocol == "kabosu-run-twice-v1":
        return (AC, "") if code == 0 else (WA, f"exit {code}")
    raise ValueError(f"unknown protocol: {protocol}")


def _tokens(data: bytes) -> list[bytes]:
    return data.split()


def compare_builtin(mode: str, output: bytes, answer: bytes, *, abs_eps: float = 1e-9,
                    rel_eps: float = 1e-9) -> tuple[str, str]:
    """Built-in comparators: exact, lines, tokens, float."""
    if mode == "exact":
        return (AC, "") if output == answer else (WA, "output differs from answer (exact)")
    if mode == "lines":
        a = [ln.rstrip() for ln in output.rstrip().splitlines()]
        b = [ln.rstrip() for ln in answer.rstrip().splitlines()]
        return (AC, "") if a == b else (WA, "lines differ")
    out_t, ans_t = _tokens(output), _tokens(answer)
    if len(out_t) != len(ans_t):
        return WA, f"token count differs: got {len(out_t)}, expected {len(ans_t)}"
    for i, (x, y) in enumerate(zip(out_t, ans_t, strict=True)):
        if x == y:
            continue
        if mode == "float":
            try:
                fx, fy = float(x), float(y)
            except ValueError:
                return WA, f"token {i + 1} differs"
            if not (math.isfinite(fx) and math.isfinite(fy)):
                return WA, f"token {i + 1} is not finite"
            if abs(fx - fy) <= abs_eps or abs(fx - fy) <= rel_eps * abs(fy):
                continue
            return WA, f"token {i + 1}: {fx!r} vs {fy!r}"
        return WA, f"token {i + 1} differs"
    return AC, ""


@dataclass
class JudgeConfig:
    """How to judge a solution's output.

    ``comparison`` is one of exact/lines/tokens/float/checker. When it is
    ``checker``, ``checker_argv`` and ``checker_protocol`` must be set.
    """

    comparison: str = "exact"
    abs_eps: float = 1e-9
    rel_eps: float = 1e-9
    checker_argv: list[str] = field(default_factory=list)
    checker_protocol: str = ""
    judge_limits: Limits = field(default_factory=lambda: Limits(wall_s=60.0))


def judge_output(cfg: JudgeConfig, *, input_path: str, output_path: str, answer_path: str,
                 work_dir: str, source_path: str = "") -> Outcome:
    """Judge a finished batch output."""
    if cfg.comparison != "checker":
        with open(output_path, "rb") as f:
            out = f.read()
        ans = b""
        if os.path.exists(answer_path):
            with open(answer_path, "rb") as f:
                ans = f.read()
        verdict, msg = compare_builtin(cfg.comparison, out, ans, abs_eps=cfg.abs_eps,
                                       rel_eps=cfg.rel_eps)
        return Outcome(verdict=verdict, message=msg)
    feedback = os.path.join(work_dir, "feedback")
    os.makedirs(feedback, exist_ok=True)
    score_path = os.path.join(work_dir, "score.txt")
    argv, stdin_path = protocol_checker_argv(
        cfg.checker_protocol, cfg.checker_argv, input_path, output_path, answer_path,
        feedback, source_path, score_path)
    log = os.path.join(work_dir, "checker.log")
    stdin = open(stdin_path, "rb") if stdin_path else subprocess.DEVNULL
    try:
        with open(log, "wb") as lf:
            proc = Process(argv, cwd=work_dir, stdin=stdin, stdout=lf, stderr=subprocess.STDOUT,
                           limits=cfg.judge_limits)
            res = proc.finish(_deadline(cfg.judge_limits))
    finally:
        if stdin_path:
            stdin.close()  # type: ignore[union-attr]
    verdict, note = protocol_verdict(cfg.checker_protocol, res)
    score = None
    if os.path.exists(score_path):
        with open(score_path, encoding="utf-8", errors="replace") as f:
            score = f.read().strip() or None
    message = _tail(log, 2000).decode("utf-8", errors="replace").strip() or note
    return Outcome(verdict=verdict, message=message, score=score,
                   processes={"checker": res}, raw_judge_exit=res.exit_code)


# ---------------------------------------------------------------------------
# Interactive
# ---------------------------------------------------------------------------


def interactor_argv(protocol: str, base: list[str], input_path: str, answer_path: str,
                    work_dir: str) -> list[str]:
    if protocol == "testlib-interactor":
        # The second argument is the transcript written by the interactor.
        # It must never be the answer file (see testlib registerInteraction).
        return base + [input_path, os.path.join(work_dir, "interactor.out"), answer_path]
    if protocol == "domjudge-validator-v9":
        feedback = os.path.join(work_dir, "feedback")
        os.makedirs(feedback, exist_ok=True)
        return base + [input_path, answer_path, feedback]
    if protocol == "yukicoder-reactive":
        return base + [input_path, answer_path, "", os.path.join(work_dir, "score.txt")]
    raise ValueError(f"unknown interactor protocol: {protocol}")


def run_interactive(
    solution_argv: list[str],
    *,
    solution_cwd: str,
    solution_limits: Limits,
    interactor_argv_full: list[str],
    interactor_protocol: str,
    work_dir: str,
    interactor_limits: Limits | None = None,
    transcript_path: str | None = None,
    case_id: str = "",
) -> Outcome:
    """Run solution and interactor with live bidirectional pipes."""
    interactor_limits = interactor_limits or Limits(
        wall_s=(solution_limits.effective_wall() or 10.0) + 5.0)
    log = Transcript(transcript_path, case_id)
    # solution stdout -> proxy -> interactor stdin
    s_out_r, s_out_w = os.pipe()
    i_in_r, i_in_w = os.pipe()
    # interactor stdout -> proxy -> solution stdin
    i_out_r, i_out_w = os.pipe()
    s_in_r, s_in_w = os.pipe()
    sol_err = open(os.path.join(work_dir, "solution.stderr"), "wb")
    int_err = open(os.path.join(work_dir, "interactor.stderr"), "wb")
    sol = Process(solution_argv, cwd=solution_cwd, stdin=s_in_r, stdout=s_out_w, stderr=sol_err,
                  limits=solution_limits)
    inter = Process(interactor_argv_full, cwd=work_dir, stdin=i_in_r, stdout=i_out_w,
                    stderr=int_err, limits=interactor_limits)
    for fd in (s_in_r, s_out_w, i_in_r, i_out_w):
        os.close(fd)
    sol_bytes = [0]
    int_bytes = [0]
    t1 = _proxy(s_out_r, i_in_w, "solution->interactor", log, sol_bytes,
                solution_limits.output_bytes)
    t2 = _proxy(i_out_r, s_in_w, "interactor->solution", log, int_bytes, None)
    sol_deadline = _deadline(solution_limits)
    int_deadline = _deadline(interactor_limits)
    first: list[str] = []

    def watch(name: str, p: Process) -> None:
        p.wait(None)
        first.append(name)

    w1 = threading.Thread(target=watch, args=("solution", sol), daemon=True)
    w2 = threading.Thread(target=watch, args=("interactor", inter), daemon=True)
    w1.start()
    w2.start()
    sres = sol.finish(sol_deadline)
    if sres.wall_timeout:
        inter.kill()
    ires = inter.finish(int_deadline)
    if ires.wall_timeout or not sol.wait(0):
        sol.kill()
        sol.wait(None)
    t1.join(5)
    t2.join(5)
    w1.join(1)
    w2.join(1)
    sol_err.close()
    int_err.close()
    log.close()
    sres.stderr_path = sol_err.name
    ires.stderr_path = int_err.name
    if solution_limits.output_bytes is not None and sol_bytes[0] > solution_limits.output_bytes:
        sres.output_exceeded = True
    run_v = classify(sres, solution_limits, _tail(sol_err.name))
    judge_v, note = protocol_verdict(interactor_protocol, ires)
    procs = {"solution": sres, "interactor": ires}
    interactor_first = bool(first) and first[0] == "interactor"
    score_path = os.path.join(work_dir, "score.txt")
    score = None
    if os.path.exists(score_path):
        with open(score_path, encoding="utf-8", errors="replace") as f:
            score = f.read().strip() or None
    if run_v in (TLE, MLE, OLE):
        return Outcome(verdict=run_v, processes=procs, score=score)
    if judge_v == JUDGE_ERROR:
        return Outcome(verdict=JUDGE_ERROR, message=note, processes=procs,
                       raw_judge_exit=ires.exit_code)
    if judge_v != AC and interactor_first:
        return Outcome(verdict=judge_v, message=note, processes=procs,
                       raw_judge_exit=ires.exit_code, score=score)
    if run_v == RE:
        return Outcome(verdict=RE, message="solution exited abnormally", processes=procs)
    return Outcome(verdict=judge_v, message=note, processes=procs,
                   raw_judge_exit=ires.exit_code, score=score)


# ---------------------------------------------------------------------------
# Solution runner used by composite modes
# ---------------------------------------------------------------------------


@dataclass
class StageSpec:
    """One stage of a composite run.

    kind: "batch" or "interactive".
    For "interactive", ``interactor_argv``/``interactor_protocol`` are used.
    """

    kind: str = "batch"
    interactor_argv: list[str] = field(default_factory=list)
    interactor_protocol: str = ""


def _fresh_dir(parent: str, name: str) -> str:
    path = os.path.join(parent, name)
    if os.path.exists(path):
        shutil.rmtree(path)
    os.makedirs(path)
    return path


# ---------------------------------------------------------------------------
# Multi-pass (DOMjudge 9 semantics)
# ---------------------------------------------------------------------------


def run_multi_pass(
    solution_argv: list[str],
    *,
    input_path: str,
    answer_path: str,
    work_dir: str,
    limits: Limits,
    validator_argv: list[str],
    max_passes: int,
    interactive: bool = False,
    validator_limits: Limits | None = None,
    case_id: str = "",
) -> Outcome:
    """DOMjudge multi-pass: re-run the solution with ``nextpass.in``.

    * every pass gets a fresh solution working directory
    * feedback files persist between passes, except ``nextpass.in``
    * the answer file is always the original one
    * limits apply per pass
    * a continuation request beyond ``max_passes`` is a judge error
    """
    validator_limits = validator_limits or Limits(wall_s=60.0)
    current_input = input_path
    passes: list[dict[str, Any]] = []
    procs: dict[str, ProcResult] = {}
    prev_feedback: str | None = None
    for n in range(1, max_passes + 1):
        pass_dir = _fresh_dir(work_dir, f"pass{n}")
        run_dir = _fresh_dir(pass_dir, "run")
        feedback = os.path.join(pass_dir, "feedback")
        if prev_feedback is not None:
            shutil.copytree(prev_feedback, feedback)
            nxt = os.path.join(feedback, "nextpass.in")
            if os.path.exists(nxt):
                os.remove(nxt)
        else:
            os.makedirs(feedback)
        pass_input = os.path.join(pass_dir, "input")
        shutil.copyfile(current_input, pass_input)
        if interactive:
            out = run_interactive(
                solution_argv, solution_cwd=run_dir, solution_limits=limits,
                interactor_argv_full=validator_argv + [pass_input, answer_path, feedback],
                interactor_protocol="domjudge-validator-v9", work_dir=pass_dir,
                interactor_limits=validator_limits,
                transcript_path=os.path.join(pass_dir, "transcript.jsonl"), case_id=case_id)
            verdict = out.verdict
            for k, v in out.processes.items():
                procs[f"pass{n}.{k}"] = v
        else:
            output = os.path.join(pass_dir, "output")
            run_v, sres = run_batch(solution_argv, cwd=run_dir, input_path=pass_input,
                                    output_path=output,
                                    stderr_path=os.path.join(pass_dir, "solution.stderr"),
                                    limits=limits)
            procs[f"pass{n}.solution"] = sres
            if run_v != AC:
                verdict = run_v
            else:
                with open(output, "rb") as stdin, \
                        open(os.path.join(pass_dir, "validator.log"), "wb") as lf:
                    vp = Process(validator_argv + [pass_input, answer_path, feedback],
                                 cwd=pass_dir, stdin=stdin, stdout=lf, stderr=subprocess.STDOUT,
                                 limits=validator_limits)
                    vres = vp.finish(_deadline(validator_limits))
                procs[f"pass{n}.validator"] = vres
                verdict, _ = protocol_verdict("domjudge-validator-v9", vres)
        nextpass = os.path.join(feedback, "nextpass.in")
        has_next = os.path.exists(nextpass)
        passes.append({"pass": n, "verdict": verdict, "nextpass": has_next})
        if verdict != AC:
            return Outcome(verdict=verdict, message=f"pass {n}: {verdict}", processes=procs,
                           passes=passes)
        if not has_next:
            return Outcome(verdict=AC, processes=procs, passes=passes)
        current_input = nextpass
        prev_feedback = feedback
    return Outcome(verdict=JUDGE_ERROR,
                   message=f"validator produced more passes than allowed ({max_passes})",
                   processes=procs, passes=passes)


# ---------------------------------------------------------------------------
# Multi-process communication (yukicoder semantics)
# ---------------------------------------------------------------------------


def run_multi_process(
    solution_argv: list[str],
    *,
    input_path: str,
    answer_path: str,
    work_dir: str,
    limits: Limits,
    manager_argv: list[str],
    processes: int = 2,
    manager_limits: Limits | None = None,
    case_id: str = "",
) -> Outcome:
    """Run ``processes`` copies of the solution connected to a manager.

    Manager FDs: 0 reads process 1's stdout, 1 writes process 1's stdin,
    3 reads process 2's stdout, 4 writes process 2's stdin (yukicoder).
    The manager receives ``INPUT ANSWER`` plus a score-file path.
    Memory is aggregated as the maximum of the solution processes.
    """
    if processes != 2:
        raise ValueError("only 2-process communication is supported")
    manager_limits = manager_limits or Limits(wall_s=(limits.effective_wall() or 10.0) + 5.0)
    log = Transcript(os.path.join(work_dir, "transcript.jsonl"), case_id)
    # Manager-side fds: m_r[i] reads from solution i, m_w[i] writes to it.
    sols: list[Process] = []
    threads: list[threading.Thread] = []
    manager_fds: dict[int, int] = {}
    to_close: list[int] = []
    counters: list[list[int]] = []
    for i in range(processes):
        so_r, so_w = os.pipe()  # solution stdout
        mr_r, mr_w = os.pipe()  # manager read end
        mw_r, mw_w = os.pipe()  # manager write end
        si_r, si_w = os.pipe()  # solution stdin
        run_dir = _fresh_dir(work_dir, f"process{i + 1}")
        err = open(os.path.join(work_dir, f"process{i + 1}.stderr"), "wb")
        p = Process(solution_argv, cwd=run_dir, stdin=si_r, stdout=so_w, stderr=err,
                    limits=limits)
        err.close()
        p.result.stderr_path = err.name
        os.close(si_r)
        os.close(so_w)
        sols.append(p)
        cnt = [0]
        counters.append(cnt)
        threads.append(_proxy(so_r, mr_w, f"process{i + 1}->manager", log, cnt,
                              limits.output_bytes))
        threads.append(_proxy(mw_r, si_w, f"manager->process{i + 1}", log, [0], None))
        read_fd, write_fd = (0, 1) if i == 0 else (3, 4)
        manager_fds[read_fd] = mr_r
        manager_fds[write_fd] = mw_w
        to_close += [mr_r, mw_w]
    score_path = os.path.join(work_dir, "score.txt")
    merr = open(os.path.join(work_dir, "manager.stderr"), "wb")
    # Arrange FDs 0..4 for the manager via a small dup2 shim in preexec.
    mlimits_fn = _limits_preexec(manager_limits)
    fdmap = dict(manager_fds)
    fdmap[2] = merr.fileno()

    def manager_preexec() -> None:
        # Copy every source fd above the target range, dup2 into place, then
        # close everything else so no unrelated pipe end is held open.
        high = {target: fcntl.fcntl(src, fcntl.F_DUPFD, 10) for target, src in fdmap.items()}
        for target, src in high.items():
            os.dup2(src, target)
        os.closerange(5, os.sysconf("SC_OPEN_MAX"))
        if mlimits_fn is not None:
            mlimits_fn()

    margv = manager_argv + [input_path, answer_path, "", score_path]
    start = time.monotonic()
    try:
        mpop = subprocess.Popen(margv, cwd=work_dir, close_fds=False,
                                start_new_session=True, preexec_fn=manager_preexec)
        mres = ProcResult(argv=margv)
        launch_ok = True
        group = _Group(mpop.pid)
        with _ACTIVE_LOCK:
            _ACTIVE.add(group)
    except OSError as exc:
        mpop = None
        mres = ProcResult(argv=margv, launch_error=str(exc))
        launch_ok = False
    for fd in to_close:
        os.close(fd)
    merr.close()
    mres.stderr_path = merr.name
    if launch_ok and mpop is not None:
        mwall = manager_limits.effective_wall()
        try:
            mpop.wait(timeout=mwall)
        except subprocess.TimeoutExpired:
            mres.wall_timeout = True
            _kill_group(mpop.pid)
            mpop.wait()
        _kill_group(mpop.pid)
        with _ACTIVE_LOCK:
            _ACTIVE.discard(group)
        mres.wall_s = time.monotonic() - start
        rc = mpop.returncode
        if rc is not None and rc < 0:
            mres.signal = -rc
        else:
            mres.exit_code = rc
    sol_results = []
    for p in sols:
        r = p.finish(time.monotonic() + 1.0 if not mres.wall_timeout else time.monotonic())
        sol_results.append(r)
    for t in threads:
        t.join(5)
    log.close()
    procs: dict[str, ProcResult] = {"manager": mres}
    run_verdicts = []
    for i, r in enumerate(sol_results):
        if limits.output_bytes is not None and counters[i][0] > limits.output_bytes:
            r.output_exceeded = True
        procs[f"process{i + 1}"] = r
        run_verdicts.append(classify(r, limits, _tail(r.stderr_path)))
    peak = max((r.max_rss_bytes or 0) for r in sol_results)
    judge_v, note = protocol_verdict("yukicoder-communication", mres)
    if mres.launch_error or mres.signal is not None or mres.wall_timeout:
        judge_v, note = protocol_verdict("yukicoder-communication", mres)
        if mres.wall_timeout and any(v == TLE for v in run_verdicts):
            judge_v, note = TLE, "solution process timed out"
        elif mres.wall_timeout:
            judge_v = TLE
            note = "manager waited past the wall limit (solution processes stalled)"
    score = None
    if os.path.exists(score_path):
        with open(score_path, encoding="utf-8", errors="replace") as f:
            score = f.read().strip() or None
    for v in (TLE, MLE, OLE, RE):
        if v in run_verdicts and judge_v in (AC, WA, TLE):
            idx = run_verdicts.index(v)
            return Outcome(verdict=v, message=f"process {idx + 1}: {v}", processes=procs,
                           score=score, passes=[{"peak_memory_bytes": peak}])
    return Outcome(verdict=judge_v, message=note, processes=procs, score=score,
                   raw_judge_exit=mres.exit_code, passes=[{"peak_memory_bytes": peak}])


# ---------------------------------------------------------------------------
# Run-twice (kabosu-run-twice-v1; modelled after Polygon runTwice)
# ---------------------------------------------------------------------------


def run_twice(
    solution_argv: list[str],
    *,
    input_path: str,
    answer_path: str,
    work_dir: str,
    limits: Limits,
    first: StageSpec,
    second: StageSpec,
    transformer_argv: list[str] | None,
    judge: JudgeConfig,
    case_id: str = "",
) -> Outcome:
    """Two runs of the same solution with independent state.

    Stage 1 reads the test input. Its output (batch stdout, or the
    interactor's output file for interactive stages) becomes the stage 2
    input, either unchanged (``transformer_argv`` is None; this is Polygon's
    ``runTwice``) or converted by the transformer (``INPUT STAGE1_OUTPUT
    STAGE2_INPUT``, exit 0 = accept, otherwise WA). Stage 2's output is
    judged with ``judge`` against the original answer.
    """
    passes: list[dict[str, Any]] = []
    procs: dict[str, ProcResult] = {}
    stage_input = input_path
    final_output = ""
    for n, stage in ((1, first), (2, second)):
        sdir = _fresh_dir(work_dir, f"run{n}")
        run_dir = _fresh_dir(sdir, "cwd")
        if stage.kind == "interactive":
            iargv = interactor_argv(stage.interactor_protocol, stage.interactor_argv,
                                    stage_input, answer_path, sdir)
            out = run_interactive(solution_argv, solution_cwd=run_dir, solution_limits=limits,
                                  interactor_argv_full=iargv,
                                  interactor_protocol=stage.interactor_protocol, work_dir=sdir,
                                  transcript_path=os.path.join(sdir, "transcript.jsonl"),
                                  case_id=case_id)
            for k, v in out.processes.items():
                procs[f"run{n}.{k}"] = v
            stage_output = os.path.join(sdir, "interactor.out")
            if not os.path.exists(stage_output):
                open(stage_output, "wb").close()
            verdict = out.verdict
        else:
            stage_output = os.path.join(sdir, "output")
            verdict, res = run_batch(solution_argv, cwd=run_dir, input_path=stage_input,
                                     output_path=stage_output,
                                     stderr_path=os.path.join(sdir, "solution.stderr"),
                                     limits=limits)
            procs[f"run{n}.solution"] = res
        passes.append({"run": n, "kind": stage.kind, "verdict": verdict})
        if verdict != AC:
            return Outcome(verdict=verdict, message=f"run {n}: {verdict}", processes=procs,
                           passes=passes)
        if n == 1 and transformer_argv is None:
            stage_input = stage_output
        elif n == 1:
            assert transformer_argv is not None
            next_input = os.path.join(work_dir, "run2.input")
            with open(os.path.join(work_dir, "transformer.log"), "wb") as lf:
                tp = Process(transformer_argv + [input_path, stage_output, next_input],
                             cwd=work_dir, stdin=subprocess.DEVNULL, stdout=lf,
                             stderr=subprocess.STDOUT, limits=Limits(wall_s=60.0))
                tres = tp.finish(_deadline(Limits(wall_s=60.0)))
            procs["transformer"] = tres
            tv, note = protocol_verdict("kabosu-run-twice-v1", tres)
            if tv != AC:
                return Outcome(verdict=tv, message=f"transformer: {note}", processes=procs,
                               passes=passes)
            if not os.path.exists(next_input):
                return Outcome(verdict=JUDGE_ERROR, message="transformer wrote no input",
                               processes=procs, passes=passes)
            stage_input = next_input
        else:
            final_output = stage_output
    if second.kind == "interactive":
        return Outcome(verdict=AC, processes=procs, passes=passes)
    jo = judge_output(judge, input_path=input_path, output_path=final_output,
                      answer_path=answer_path, work_dir=work_dir)
    jo.processes.update(procs)
    jo.passes = passes
    return jo


def make_temp_dir(parent: str | None = None, prefix: str = "kabosu-") -> str:
    return tempfile.mkdtemp(prefix=prefix, dir=parent)
