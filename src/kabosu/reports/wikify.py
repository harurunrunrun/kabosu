"""wikify: test status reports for PukiWiki (Rime ``wikify``/``wikify_full`` equivalent).

``build`` renders from the latest test run without touching the network and
refuses results that no longer match the built test data. ``publish`` posts a
built report; ``run`` does clean/test/build/publish in one go (``skip_clean``
skips only the clean step, never the tests).
"""

from __future__ import annotations

import getpass
import hashlib
import html
import json
import re
import socket
import subprocess
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from kabosu.build.output import OutputLayout
from kabosu.errors import KabosuError
from kabosu.infrastructure import credentials
from kabosu.infrastructure.fs import atomic_write_bytes, atomic_write_json, fingerprint, read_json
from kabosu.infrastructure.http import HttpClient, HttpError
from kabosu.model import ProjectSpec

GOOD, NOTBAD, BAD, NA = "good", "notbad", "bad", "na"
BG = {GOOD: "BGCOLOR(#ccffcc):", NOTBAD: "BGCOLOR(#ffffcc):", BAD: "BGCOLOR(#ffcccc):",
      NA: "BGCOLOR(#cccccc):"}
CELL = {GOOD: "&#x25cb;", NOTBAD: "&#x25b3;", BAD: "&#xd7;", NA: "-"}


def esc(text: str) -> str:
    """Escape text for a PukiWiki table cell."""
    t = str(text).replace("&", "&amp;").replace("|", "&#x7c;").replace("\r\n", "\n")
    t = t.replace("\n", "&br;").replace("[[", "&#x5b;&#x5b;").replace("]]", "&#x5d;&#x5d;")
    return t


def _current_testsets(project: ProjectSpec, layout: OutputLayout) -> str:
    fps = []
    for p in project.problems:
        for t in p.testsets:
            m = layout.testset_dir(p.id, t.id) / "manifest.json"
            if m.is_file():
                fps.append(read_json(m)["fingerprint"])
    return fingerprint(fps)


def report_model(project: ProjectSpec, layout: OutputLayout, *, allow_stale: bool = False
                 ) -> dict[str, Any]:
    res_path = layout.area("reports", "test-results.json")
    if not res_path.is_file():
        raise KabosuError("no test results", hint="run 'kabosu test' first")
    results = read_json(res_path)
    current = _current_testsets(project, layout)
    stale = results["fingerprint"] != current
    if stale and not allow_stale:
        raise KabosuError("test results do not match the current test data",
                          hint="run 'kabosu test' (or 'kabosu wikify run') before building")
    rev = subprocess.run(["git", "show", "-s", "--oneline"], cwd=project.root,
                         capture_output=True, text=True).stdout.strip().replace("\n", " ")
    problems = []
    for p in project.problems:
        rs = [r for r in results["results"] if r["problem_id"] == p.id]
        cases: dict[str, dict[str, Any]] = {}
        for t in p.testsets:
            m = layout.testset_dir(p.id, t.id) / "manifest.json"
            if m.is_file():
                for c in read_json(m)["cases"]:
                    f = layout.testset_dir(p.id, t.id) / "cases"
                    cases[c["id"]] = {"id": c["id"], "sha256": c["input_sha256"],
                                      "md5": hashlib.md5((f / f"{c['id']}.in").read_bytes())
                                      .hexdigest()[:7],
                                      "insize": (f / f"{c['id']}.in").stat().st_size,
                                      "outsize": (f / f"{c['id']}.ans").stat().st_size,
                                      "comment": c.get("comment", "")}
        correct = [r for r in rs if p.solution(r["solution_id"]).expectation.result == "accepted"]
        agreed = [r for r in correct if r["expected"]["satisfied"] and not r.get("error")]
        n_c, n_i = len(correct), len(rs) - len(correct)
        has_custom = p.judge.comparison == "checker" or p.judge.mode != "batch"
        problems.append({
            "id": p.id, "title": p.title, "wiki_name": p.wiki.page or p.title,
            "assignees": ",".join(p.wiki.assignees),
            "solution_state": GOOD if n_c >= 2 else NOTBAD if n_c >= 1 else BAD,
            "solutions": f"{n_c}+{n_i}",
            "input_state": GOOD if len(cases) >= 20 else BAD, "inputs": str(len(cases)),
            "output_state": GOOD if n_c >= 2 and len(agreed) == n_c else
            NOTBAD if len(agreed) >= 2 else BAD,
            "outputs": f"{len(agreed)}/{n_c}",
            "validator": GOOD if any(t.validators for t in p.testsets) else BAD,
            "judge": (GOOD if has_custom else BAD) if p.wiki.requires_custom_judge else NA,
            "mode": p.judge.mode,
            "all_expected": all(r["expected"]["satisfied"] and not r.get("error") for r in rs),
            "cases": list(cases.values()),
            "solutions_detail": [{
                "name": r["solution_id"], "expected": r["expected"]["satisfied"],
                "detail": r["expected"]["detail"],
                "verdicts": {c["case_id"]: {"verdict": c["verdict"], "time": c["time_s"]}
                             for c in r["cases"]}} for r in sorted(rs, key=lambda x:
                                                                   x["solution_id"])],
            "statement": any(layout.area("statements").glob(f"*/{p.id}.*"))
            if layout.area("statements").is_dir() else False,
            "editorial": any(layout.area("editorials").glob(f"*/{p.id}.*"))
            if layout.area("editorials").is_dir() else False,
        })
    return {"project": project.id, "rev": rev, "run_id": results["run_id"],
            "test_fingerprint": results["fingerprint"], "stale": stale,
            "errors": results["errors"], "warnings": results["warnings"],
            "problems": problems}


def render_summary(model: dict[str, Any], *, show_user: bool, user: str, host: str) -> str:
    who = f", uploaded by {user} @ {host}" if show_user else ""
    lines = ["#contents",
             f"このセクションは kabosu wikify により自動生成されています (rev.{esc(model['rev'])}, "
             f"test run {model['run_id']}{who})", "", "** Summary",
             "|||CENTER:|CENTER:|CENTER:|CENTER:|CENTER:|c",
             "|~問題|~担当|~解答|~入力|~出力|~入検|~出検|"]
    for p in model["problems"]:
        lines.append(
            f"|[[{esc(p['title'])}>{esc(p['wiki_name'])}]]| {esc(p['assignees'])} |"
            f"{BG[p['solution_state']]} {p['solutions']} |{BG[p['input_state']]} {p['inputs']} |"
            f"{BG[p['output_state']]} {p['outputs']} |{BG[p['validator']]} {CELL[p['validator']]}"
            f" |{BG[p['judge']]} {CELL[p['judge']]} |")
    lines += ["", "** kabosu status", "|~問題|~実行方式|~期待一致|~問題文|~解説|h"]
    for p in model["problems"]:
        ok = GOOD if p["all_expected"] else BAD
        lines.append(f"|{esc(p['title'])}|{p['mode']}|{BG[ok]} {CELL[ok]}|"
                     f"{CELL[GOOD if p['statement'] else NA]}|"
                     f"{CELL[GOOD if p['editorial'] else NA]}|")
    if model["errors"] or model["warnings"]:
        lines += ["", "** Error Messages"]
        if model["errors"]:
            lines.append(":COLOR(red):ERROR:|")
            lines += [f"--{esc(e)}" for e in model["errors"]]
        if model["warnings"]:
            lines.append(":COLOR(yellow):WARNING:|")
            lines += [f"--{esc(w)}" for w in model["warnings"]]
    return "\n".join(lines) + "\n"


def render_full(model: dict[str, Any], **kw: Any) -> str:
    lines = [render_summary(model, **kw), "** Detail"]
    for p in model["problems"]:
        sols = p["solutions_detail"]
        lines.append(f"***{esc(p['title'])}")
        head = "|CENTER:~testcase|CENTER:~in|CENTER:~diff|CENTER:~md5"
        head += "".join(f"|CENTER:~{esc(s['name'].replace('-', ' ').replace('_', ' '))} "
                        for s in sols)
        lines.append(head + "|CENTER:~Comments|h")
        lines.append("|LEFT:|RIGHT:|RIGHT:|LEFT:" + "|RIGHT:" * len(sols) + "|LEFT:|c")
        for c in p["cases"]:
            row = (f"|{esc(c['id'].replace('-', ' ').replace('_', ' '))} | {c['insize']}B | "
                   f"{c['outsize']}B | {c['md5']} ")
            for s in sols:
                v = s["verdicts"].get(c["id"])
                if v is None:
                    row += f"|{BG[NA]} - "
                elif v["verdict"] == "AC":
                    t = v["time"]
                    row += f"|{BG[GOOD]} {t:.2f}s " if t is not None else f"|{BG[GOOD]} AC "
                else:
                    row += f"|{BG[BAD]} {v['verdict']} "
            lines.append(row + f"| {esc(c['comment'])}|")
        lines.append("")
    return "\n".join(lines)


def build(project: ProjectSpec, layout: OutputLayout, *, style: str | None = None,
          allow_stale: bool = False) -> dict[str, Path]:
    model = report_model(project, layout, allow_stale=allow_stale)
    cfg = project.wikify
    show_user = bool(cfg and getattr(cfg, "show_user", False))
    user, host = getpass.getuser(), socket.gethostname()
    out = layout.area("reports", "wikify")
    out.mkdir(parents=True, exist_ok=True)
    atomic_write_json(out / "report.json", model)
    (out / "summary.pukiwiki").write_text(
        render_summary(model, show_user=show_user, user=user, host=host), encoding="utf-8")
    (out / "full.pukiwiki").write_text(
        render_full(model, show_user=show_user, user=user, host=host), encoding="utf-8")
    return {"report": out / "report.json", "summary": out / "summary.pukiwiki",
            "full": out / "full.pukiwiki"}


# ---------------------------------------------------------------------------
# PukiWiki publisher
# ---------------------------------------------------------------------------


class _EditForm(HTMLParser):
    """Collect the fields of the PukiWiki edit form (the one with cmd=edit)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[dict[str, str]] = []
        self._current: dict[str, str] | None = None
        self._textarea: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "form":
            self._current = {}
        elif self._current is not None and tag == "input" and a.get("name"):
            if a.get("type") not in ("submit", "button", "checkbox") or a.get("checked"):
                self._current[a["name"]] = a.get("value", "")
        elif self._current is not None and tag == "textarea" and a.get("name"):
            self._textarea = a["name"]
            self._current[self._textarea] = ""

    def handle_data(self, data: str) -> None:
        if self._current is not None and self._textarea:
            self._current[self._textarea] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "textarea":
            self._textarea = None
        elif tag == "form" and self._current is not None:
            self.forms.append(self._current)
            self._current = None


def _edit_form(page_html: str, page: str) -> dict[str, str]:
    p = _EditForm()
    p.feed(page_html)
    for f in p.forms:
        if f.get("cmd") == "edit" and "digest" in f and f.get("page") == page:
            if not re.fullmatch(r"[0-9a-f]{32}", f["digest"]):
                raise KabosuError(f"unexpected digest format in the edit form: {f['digest']!r}")
            return f
    raise KabosuError("PukiWiki edit form not found (authentication failure, frozen page or "
                      "unsupported PukiWiki version)")


def _source(client: HttpClient, page_q: str, encoding: str) -> str | None:
    r = client.request("GET", f"?cmd=source&page={page_q}")
    text = r.body.decode(encoding, errors="replace")
    m = re.search(r'<pre id="source">(.*?)</pre>', text, flags=re.S)
    return html.unescape(m.group(1)) if m else None


def publish(project: ProjectSpec, layout: OutputLayout, *, style: str | None = None,
            force: bool = False) -> dict[str, Any]:
    cfg = project.wikify
    if cfg is None:
        raise KabosuError("no [reports.wikify] configuration", file=project.config_path)
    style = style or cfg.style
    path = layout.area("reports", "wikify", f"{style}.pukiwiki")
    if not path.is_file():
        raise KabosuError(f"{path} not built", hint="run 'kabosu wikify build'")
    content = path.read_text(encoding="utf-8")
    enc = cfg.encoding
    headers: dict[str, str] = {}
    if cfg.credential_ref:
        cred = credentials.resolve(cfg.credential_ref, root=project.root, rime=project.rime,
                                   what="PukiWiki credentials")
        user, password = credentials.split_basic(cred)
        if user or password:
            headers = HttpClient.basic_auth(user, password)
    client = HttpClient(base_url=cfg.url, headers=headers)
    page_q = urllib.parse.quote(cfg.page.encode(enc))
    state_path = layout.area("uploads", "wikify", "state.json")
    state = read_json(state_path) if state_path.is_file() else {}
    key = f"{cfg.url}|{cfg.page}"
    try:
        current = _source(client, page_q, enc)
        normalized = content.replace("\r\n", "\n").rstrip("\n")
        if current is not None and current.rstrip("\n") == normalized:
            return {"status": "unchanged", "page": cfg.page}
        last = state.get(key)
        if current not in (None, "") and last is not None and \
                current.rstrip("\n") != last.rstrip("\n") and not force:
            return {"status": "conflict", "page": cfg.page,
                    "detail": "the page was edited by someone else since kabosu's last "
                              "publish; merge manually or publish with force"}
        form_html = client.request("GET", f"?cmd=edit&page={page_q}").body.decode(
            enc, errors="replace")
        form = _edit_form(form_html, cfg.page)
        form["msg"] = content
        form.pop("cancel", None)
        form["write"] = "ページの更新"
        form["encode_hint"] = "ぷ"
        body = urllib.parse.urlencode({k: v.encode(enc) for k, v in form.items()}).encode()
        resp = client.request("POST", "", body=body,
                              content_type="application/x-www-form-urlencoded", idempotent=True)
        resp_text = resp.body.decode(enc, errors="replace")
        if "更新の衝突" in resp_text or "collided" in resp_text.lower():
            return {"status": "conflict", "page": cfg.page, "detail": "PukiWiki reported a "
                    "collision"}
        after = _source(client, page_q, enc)
    except HttpError as exc:
        if exc.status in (401, 403):
            return {"status": "auth-failed", "page": cfg.page, "detail": str(exc)}
        raise
    if after is None or after.rstrip("\n") != normalized:
        return {"status": "failed", "page": cfg.page,
                "detail": "the page content after posting differs from the report"}
    state[key] = normalized
    atomic_write_bytes(state_path, json.dumps(state, ensure_ascii=False).encode("utf-8"))
    return {"status": "updated", "page": cfg.page}


def run(project: ProjectSpec, layout: OutputLayout, toolchain: Any, *, style: str | None = None,
        skip_clean: bool = False, jobs: int = 1) -> dict[str, Any]:
    from kabosu.judging.runner import RunOptions, run_tests

    if not skip_clean:
        layout.clean()
        layout.ensure()
    run_tests(project, layout, toolchain, RunOptions(jobs=jobs))
    build(project, layout, style=style)
    return publish(project, layout, style=style)
