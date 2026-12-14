from __future__ import annotations

from pathlib import Path

from kabosu.execution import engine as E


def test_batch_ok_and_output(tmp_path: Path, py) -> None:
    sol = py("sol.py", "a, b = map(int, input().split())\nprint(a + b)\n")
    inp = tmp_path / "in"
    inp.write_text("1 2\n")
    v, res = E.run_batch(sol, cwd=str(tmp_path), input_path=str(inp),
                         output_path=str(tmp_path / "out"), stderr_path=str(tmp_path / "err"),
                         limits=E.Limits(time_s=2))
    assert v == E.AC
    assert (tmp_path / "out").read_text() == "3\n"
    assert res.cpu_s is not None and res.max_rss_bytes is not None


def test_batch_tle_cpu(tmp_path: Path, py) -> None:
    sol = py("loop.py", "while True:\n    pass\n")
    v, res = E.run_batch(sol, cwd=str(tmp_path), input_path=None,
                         output_path=str(tmp_path / "out"), stderr_path=str(tmp_path / "err"),
                         limits=E.Limits(time_s=0.3))
    assert v == E.TLE


def test_batch_tle_wall_sleep(tmp_path: Path, py) -> None:
    sol = py("sleep.py", "import time\ntime.sleep(30)\n")
    v, res = E.run_batch(sol, cwd=str(tmp_path), input_path=None,
                         output_path=str(tmp_path / "out"), stderr_path=str(tmp_path / "err"),
                         limits=E.Limits(time_s=0.2, wall_s=0.5))
    assert v == E.TLE and res.wall_timeout


def test_batch_re_and_mle_and_ole(tmp_path: Path, py) -> None:
    re_ = py("re.py", "raise SystemExit(3)\n")
    v, _ = E.run_batch(re_, cwd=str(tmp_path), input_path=None, output_path=str(tmp_path / "o"),
                       stderr_path=str(tmp_path / "e"), limits=E.Limits(time_s=2))
    assert v == E.RE
    mle = py("mle.py", "x = bytearray(512 * 1024 * 1024)\nprint(len(x))\n")
    v, _ = E.run_batch(mle, cwd=str(tmp_path), input_path=None, output_path=str(tmp_path / "o"),
                       stderr_path=str(tmp_path / "e"),
                       limits=E.Limits(time_s=5, memory_bytes=128 * 1024 * 1024))
    assert v == E.MLE
    ole = py("ole.py", "import sys\nsys.stdout.write('x' * (4 * 1024 * 1024))\n")
    v, _ = E.run_batch(ole, cwd=str(tmp_path), input_path=None, output_path=str(tmp_path / "o"),
                       stderr_path=str(tmp_path / "e"),
                       limits=E.Limits(time_s=5, output_bytes=1024 * 1024))
    assert v == E.OLE


def test_grandchildren_are_killed(tmp_path: Path, py) -> None:
    marker = tmp_path / "marker"
    sol = py("fork.py", f"""
import subprocess, sys, time
subprocess.Popen([sys.executable, '-c', "import time; time.sleep(3); open(%r, 'w').write('x')" % {str(marker)!r}])
time.sleep(30)
""")
    v, _ = E.run_batch(sol, cwd=str(tmp_path), input_path=None, output_path=str(tmp_path / "o"),
                       stderr_path=str(tmp_path / "e"), limits=E.Limits(time_s=0.2, wall_s=0.5))
    assert v == E.TLE
    import time
    time.sleep(3.5)
    assert not marker.exists()


def test_builtin_comparators() -> None:
    assert E.compare_builtin("exact", b"1\n", b"1\n")[0] == E.AC
    assert E.compare_builtin("exact", b"1", b"1\n")[0] == E.WA
    assert E.compare_builtin("tokens", b"1  2\n", b"1\n2")[0] == E.AC
    assert E.compare_builtin("float", b"1.0000001", b"1.0", abs_eps=1e-6)[0] == E.AC
    assert E.compare_builtin("float", b"1.1", b"1.0", abs_eps=1e-6, rel_eps=1e-6)[0] == E.WA
    assert E.compare_builtin("float", b"nan", b"1.0")[0] == E.WA


GUESS_INTERACTOR = """
import sys
secret = int(open(sys.argv[1]).read())
transcript = open(sys.argv[2], 'w')
for _ in range(20):
    line = sys.stdin.readline()
    if not line:
        sys.exit(2)
    g = int(line)
    transcript.write(str(g) + '\\n')
    if g == secret:
        print('OK', flush=True)
        sys.exit(0)
    print('LOW' if g < secret else 'HIGH', flush=True)
sys.exit(1)
"""

GUESS_SOLUTION = """
lo, hi = 1, 1000
while True:
    m = (lo + hi) // 2
    print(m, flush=True)
    r = input()
    if r == 'OK':
        break
    if r == 'LOW':
        lo = m + 1
    else:
        hi = m - 1
"""


def _interactive(tmp_path: Path, py, sol_body: str, limits: E.Limits | None = None) -> E.Outcome:
    inter = py("inter.py", GUESS_INTERACTOR)
    sol = py("sol.py", sol_body)
    inp = tmp_path / "in"
    inp.write_text("777\n")
    ans = tmp_path / "ans"
    ans.write_text("")
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    argv = E.interactor_argv("testlib-interactor", inter, str(inp), str(ans), str(work))
    return E.run_interactive(sol, solution_cwd=str(work), solution_limits=limits or E.Limits(time_s=2),
                             interactor_argv_full=argv, interactor_protocol="testlib-interactor",
                             work_dir=str(work), transcript_path=str(work / "t.jsonl"), case_id="c1")


def test_interactive_ac_and_transcript(tmp_path: Path, py) -> None:
    out = _interactive(tmp_path, py, GUESS_SOLUTION)
    assert out.verdict == E.AC, out
    log = (tmp_path / "work" / "t.jsonl").read_text()
    assert "solution->interactor" in log and '"case": "c1"' in log
    # The answer file is never overwritten by the interactor transcript.
    assert (tmp_path / "ans").read_text() == ""


def test_interactive_wa_tle_re(tmp_path: Path, py) -> None:
    assert _interactive(tmp_path, py, "for i in range(30):\n    print(1, flush=True)\n    input()\n").verdict == E.WA
    assert _interactive(tmp_path, py, "import time\ntime.sleep(60)\n",
                        E.Limits(time_s=0.3, wall_s=1)).verdict == E.TLE
    assert _interactive(tmp_path, py, "raise SystemExit(5)\n").verdict in (E.RE, E.PE)


def test_interactive_early_eof_does_not_hang(tmp_path: Path, py) -> None:
    out = _interactive(tmp_path, py, "pass\n")
    assert out.verdict in (E.RE, E.PE, E.WA)


# Multi-pass: pass 1 the solution sees "1 x", must echo x+1; validator writes nextpass.in
VALIDATOR_MP = """
import os, sys
inp, ans, fb = sys.argv[1:4]
kind, val = open(inp).read().split()
out = sys.stdin.read().split()
state = os.path.join(fb, 'state')
if kind == '1':
    if out != [str(int(val) + 1)]:
        sys.exit(43)
    open(state, 'w').write(val)
    open(os.path.join(fb, 'nextpass.in'), 'w').write('2 ' + out[0])
    sys.exit(42)
orig = open(state).read()
sys.exit(42 if out == [orig] else 43)
"""

SOL_MP_OK = """
import os
kind, val = input().split()
assert not os.path.exists('leftover')
open('leftover', 'w').write('x')
print(int(val) + 1 if kind == '1' else int(val) - 1)
"""


def _mp(tmp_path: Path, py, sol_body: str, max_passes: int = 2,
        validator: str = VALIDATOR_MP, limits: E.Limits | None = None) -> E.Outcome:
    val = py("val.py", validator)
    sol = py("sol.py", sol_body)
    inp = tmp_path / "in"
    inp.write_text("1 41\n")
    ans = tmp_path / "ans"
    ans.write_text("original\n")
    work = tmp_path / "mp"
    work.mkdir(exist_ok=True)
    return E.run_multi_pass(sol, input_path=str(inp), answer_path=str(ans), work_dir=str(work),
                            limits=limits or E.Limits(time_s=2), validator_argv=val,
                            max_passes=max_passes)


def test_multi_pass_ac_with_state_isolation(tmp_path: Path, py) -> None:
    out = _mp(tmp_path, py, SOL_MP_OK)
    assert out.verdict == E.AC, out
    assert [p["pass"] for p in out.passes] == [1, 2]
    # feedback persisted (state) but nextpass.in removed in pass 2
    assert (tmp_path / "mp" / "pass2" / "feedback" / "state").exists()
    assert not (tmp_path / "mp" / "pass2" / "feedback" / "nextpass.in").exists()
    assert (tmp_path / "ans").read_text() == "original\n"


def test_multi_pass_wa_each_pass(tmp_path: Path, py) -> None:
    out = _mp(tmp_path, py, "print(0)\n")
    assert out.verdict == E.WA and len(out.passes) == 1
    out = _mp(tmp_path, py, "k, v = input().split()\nprint(int(v) + 1)\n")
    assert out.verdict == E.WA and len(out.passes) == 2


def test_multi_pass_tle_re_in_second_pass(tmp_path: Path, py) -> None:
    body = "import time\nk, v = input().split()\nif k == '2':\n    time.sleep(60)\nprint(int(v)+1)\n"
    out = _mp(tmp_path, py, body, limits=E.Limits(time_s=0.3, wall_s=0.8))
    assert out.verdict == E.TLE and len(out.passes) == 2
    body = "k, v = input().split()\nif k == '2':\n    raise SystemExit(1)\nprint(int(v)+1)\n"
    out = _mp(tmp_path, py, body)
    assert out.verdict == E.RE and len(out.passes) == 2


def test_multi_pass_limit_exceeded_is_judge_error(tmp_path: Path, py) -> None:
    out = _mp(tmp_path, py, SOL_MP_OK, max_passes=1)
    assert out.verdict == E.JUDGE_ERROR


MANAGER = """
import os, sys
r1 = os.fdopen(0, 'r'); w1 = os.fdopen(1, 'w')
r2 = os.fdopen(3, 'r'); w2 = os.fdopen(4, 'w')
secret = open(sys.argv[1]).read().strip()
w1.write('1 ' + secret + '\\n'); w1.flush()
msg = r1.readline().strip()
w2.write('2 ' + msg + '\\n'); w2.flush()
got = r2.readline().strip()
sys.exit(0 if got == secret else 1)
"""

COMM_SOL = """
role, data = input().split()
print(data[::-1], flush=True)
"""


def _comm(tmp_path: Path, py, body: str, limits: E.Limits | None = None) -> E.Outcome:
    man = py("man.py", MANAGER)
    sol = py("sol.py", body)
    inp = tmp_path / "in"
    inp.write_text("abcdef\n")
    ans = tmp_path / "ans"
    ans.write_text("")
    work = tmp_path / "comm"
    work.mkdir(exist_ok=True)
    return E.run_multi_process(sol, input_path=str(inp), answer_path=str(ans), work_dir=str(work),
                               limits=limits or E.Limits(time_s=2), manager_argv=man)


def test_multi_process_ac(tmp_path: Path, py) -> None:
    out = _comm(tmp_path, py, COMM_SOL)
    assert out.verdict == E.AC, out


def test_multi_process_wa(tmp_path: Path, py) -> None:
    out = _comm(tmp_path, py, "role, data = input().split()\nprint(data + 'x', flush=True)\n")
    assert out.verdict == E.WA


def test_multi_process_one_side_hangs(tmp_path: Path, py) -> None:
    body = "import time\nrole, data = input().split()\nif role == '2':\n    time.sleep(60)\nprint(data[::-1], flush=True)\n"
    out = _comm(tmp_path, py, body, E.Limits(time_s=0.3, wall_s=1))
    assert out.verdict == E.TLE


def test_multi_process_one_side_crashes(tmp_path: Path, py) -> None:
    body = "role, data = input().split()\nif role == '1':\n    raise SystemExit(9)\nprint(data[::-1], flush=True)\n"
    out = _comm(tmp_path, py, body)
    assert out.verdict in (E.RE, E.WA)


TRANSFORMER = """
import sys
inp, out1, nxt = sys.argv[1:4]
data = open(out1).read().strip()
if not data.isdigit():
    sys.exit(1)
open(nxt, 'w').write('decode ' + data + '\\n')
"""

RT_SOL = """
cmd, val = input().split()
if cmd == 'encode':
    print(int(val) * 3)
else:
    print(int(val) // 3)
"""


def test_run_twice_batch(tmp_path: Path, py) -> None:
    tr = py("tr.py", TRANSFORMER)
    sol = py("sol.py", RT_SOL)
    inp = tmp_path / "in"
    inp.write_text("encode 14\n")
    ans = tmp_path / "ans"
    ans.write_text("14\n")
    work = tmp_path / "rt"
    work.mkdir()
    out = E.run_twice(sol, input_path=str(inp), answer_path=str(ans), work_dir=str(work),
                      limits=E.Limits(time_s=2), first=E.StageSpec(), second=E.StageSpec(),
                      transformer_argv=tr, judge=E.JudgeConfig(comparison="tokens"))
    assert out.verdict == E.AC, out
    bad = py("bad.py", "cmd, val = input().split()\nprint(int(val) + 1)\n")
    out = E.run_twice(bad, input_path=str(inp), answer_path=str(ans), work_dir=str(work),
                      limits=E.Limits(time_s=2), first=E.StageSpec(), second=E.StageSpec(),
                      transformer_argv=tr, judge=E.JudgeConfig(comparison="tokens"))
    assert out.verdict == E.WA


def test_run_twice_identity_transfer(tmp_path: Path, py) -> None:
    # Polygon runTwice: the first run's output is the second run's input.
    sol = py("sol.py", RT_SOL)
    first_in = tmp_path / "in"
    first_in.write_text("encode 14\n")
    ans = tmp_path / "ans"
    ans.write_text("14\n")
    work = tmp_path / "rt"
    work.mkdir()
    # Stage 1 prints "42"; stage 2 gets "42" and must handle a one-token input.
    body = "t = input().split()\nprint('decode', int(t[1]) * 3) if t[0] == 'encode' else " \
           "print(int(t[1]) // 3)\n"
    sol = py("sol2.py", body)
    out = E.run_twice(sol, input_path=str(first_in), answer_path=str(ans), work_dir=str(work),
                      limits=E.Limits(time_s=2), first=E.StageSpec(), second=E.StageSpec(),
                      transformer_argv=None, judge=E.JudgeConfig(comparison="tokens"))
    assert out.verdict == E.AC, out
