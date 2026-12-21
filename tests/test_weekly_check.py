"""The weekly GitHub check (.github/workflows/tests.yml): every job feeds the owner's email, the email says what a
failure means, and tools/upstream-check.sh tells a newer tool from the tested one. GitHub, PyPI and gh are stand-ins
here: nothing goes out."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows" / "tests.yml"
GH_BASH = ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c"]   # (how GitHub runs a step's `run:`)
PUSH_ONLY = {"screenshots"}          # (the demo pictures: refreshed by a push to main, never by the weekly run)


def _wf() -> dict:
    return yaml.safe_load(WF.read_text())


def _on(wf: dict) -> dict:
    return wf.get("on", wf.get(True))       # (YAML 1.1 reads a bare `on:` as True)


def test_every_weekly_job_feeds_the_owners_email():
    wf = _wf()
    assert any(c.get("cron") for c in _on(wf)["schedule"]), "no weekly schedule"
    jobs, tell = wf["jobs"], wf["jobs"]["tell-the-owner"]
    weekly = {n for n, j in jobs.items() if n not in PUSH_ONLY | {"tell-the-owner"}}
    for n in weekly:                          # (each runs on the schedule: none is left out with an `if`)
        cond = str(jobs[n].get("if", ""))
        assert "!= 'schedule'" not in cond, f"{n} doesn't run weekly"
    assert set(tell["needs"]) == weekly, f"jobs the email doesn't hear about: {weekly - set(tell['needs'])}"
    assert "always()" in tell["if"] and "schedule" in tell["if"]
    assert "inputs.practice" in tell["if"] and "practice" in _on(wf)["workflow_dispatch"]["inputs"], \
        "the practice run (to see the email arrive) can't be started"
    assert jobs["keep-the-weekly-run-on"]["permissions"] == {"actions": "write"}
    env, run = tell["steps"][0]["env"], tell["steps"][0]["run"]
    for n in weekly:                          # (and its result is read, and said)
        var = next((k for k, v in env.items() if v == f"${{{{ needs.{n}.result }}}}"), None)
        assert var and f'"${var}" = success' in run, f"the email never says whether {n} failed"
    for n in PUSH_ONLY:
        assert "github.event_name == 'push'" in jobs[n]["if"], f"{n} would run (and push) on the weekly run"
    assert tell["permissions"] == {"issues": "write"}, "the email step needs only issues, nothing more"


def _tell(tmp_path, **results) -> tuple[list[str], str]:
    """Runs the tell-the-owner step's script with a stand-in gh; returns the gh calls and the issue text."""
    step = _wf()["jobs"]["tell-the-owner"]["steps"][0]
    b = tmp_path / "bin"
    b.mkdir(parents=True, exist_ok=True)
    calls = tmp_path / "gh-calls"
    (b / "gh").write_text('#!/bin/bash\nprintf "%s\\0" "$@" >> "$CALLS"; printf "\\036" >> "$CALLS"\n'
                          '[ "$1 $2" = "issue list" ] && printf "%s" "${OPEN_ISSUE:-}"\nexit 0\n')
    (b / "gh").chmod(0o755)
    env = {k: "" for k in step["env"]} | {"PATH": f"{b}:{os.environ['PATH']}", "CALLS": str(calls),
                                          "OWNER": "the-owner", "RUN": "https://example.invalid/run/1"}
    env |= {k: "success" for k in step["env"] if k.startswith("R_")}
    env |= results
    r = subprocess.run(GH_BASH + [step["run"]], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    said = [c.split("\0")[:-1] for c in calls.read_text().split("\036")[:-1]] if calls.exists() else []
    body = next((c[c.index("--body") + 1] for c in said if "--body" in c), "")
    return [" ".join(c[:2]) for c in said], body


def test_a_quiet_week_sends_nothing(tmp_path):
    calls, _ = _tell(tmp_path, SAID="✅ rclone 1.76.1 is the newest\n✅ textual 8.2.8 is the newest")
    assert calls == []


def test_the_email_says_what_broke_and_how_urgent(tmp_path):
    cases = [("R_SCREENS", "failure", "🔴 The app's own tests failed"),
             ("R_TOOLS", "failure", "🔴 A backup made with the real tools"),
             ("R_PY", "cancelled", "🟠 The tests failed on the oldest or newest Python"),
             ("R_TX", "failure", "🟡 The newest Textual"),
             ("R_UP", "skipped", "⚪ Couldn't ask which tool versions are out")]
    for var, res, words in cases:
        calls, body = _tell(tmp_path / var, **{var: res})
        assert calls == ["issue list", "issue create"], (var, calls)
        assert words in body and body.startswith("@the-owner "), (var, body)
        assert "https://example.invalid/run/1" in body and "don't need the app" in body
        assert sum(line.startswith("- ") for line in body.splitlines()) == 1, (var, body)   # (only what happened)


def test_newer_tools_and_lookups_that_failed_are_both_said(tmp_path):
    said = "🆕 restic 0.21.0 is out (the tests use 0.20.0)\n❔ kopia: couldn't ask GitHub\n✅ borg 1.4.5 is the newest"
    calls, body = _tell(tmp_path, SAID=said)
    assert calls == ["issue list", "issue create"]
    assert "🟡 A newer tool is out" in body and "⚪ Couldn't ask which versions of some tools" in body
    assert said in body                       # (the versions themselves, as the check said them)


def test_an_open_issue_gets_a_comment_not_a_second_issue(tmp_path):
    calls, body = _tell(tmp_path, R_TOOLS="failure", OPEN_ISSUE="42")
    assert calls == ["issue list", "issue comment"] and "🔴" in body


def test_odd_characters_in_what_was_said_come_through_as_they_are(tmp_path):
    said = "🆕 kopia 1.0% done \\n `x` $(id) is out"
    _calls, body = _tell(tmp_path, SAID=said)
    assert said in body


# --- tools/upstream-check.sh ------------------------------------------------------------------------------------

def _upstream(tmp_path, answers: dict, tools: str | None = None, textual_pin: str = "8.2.8") -> tuple[int, list[str]]:
    """Runs a copy of the check with a stand-in curl: answers maps 'owner/repo' or 'pypi' to a JSON text, or None
    for no answer. tools: the newest-tools.txt lines (default: the real list)."""
    (tmp_path / "tools").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    shutil.copy(ROOT / "tools" / "upstream-check.sh", tmp_path / "tools")
    (tmp_path / "tests" / "newest-tools.txt").write_text(tools if tools is not None else
                                                         (ROOT / "tests" / "newest-tools.txt").read_text())
    (tmp_path / "tests" / "requirements.txt").write_text(f"pytest==9.0.0\ntextual=={textual_pin}\n")
    ans = tmp_path / "answers"
    ans.mkdir()
    for k, v in answers.items():
        if v is not None:
            (ans / k.replace("/", "_")).write_text(v)
    b = tmp_path / "bin"
    b.mkdir()
    (b / "curl").write_text('#!/bin/bash\nfor a; do u=$a; done\n'
                            'case "$u" in */repos/*) k=${u#*/repos/}; k=${k%/releases/latest}; k=${k//\\//_} ;;'
                            ' *pypi.org*) k=pypi ;; *) exit 6 ;; esac\n'
                            '[ -f "$ANS/$k" ] || exit 22\ncat "$ANS/$k"\n')
    (b / "curl").chmod(0o755)
    env = {"PATH": f"{b}:{os.environ['PATH']}", "ANS": str(ans), "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(tmp_path / "tools" / "upstream-check.sh")], env=env, capture_output=True,
                       text=True, timeout=60)
    return r.returncode, r.stdout.splitlines()


def _tested() -> dict:
    return {ln.split()[0]: ln.split()[1] for ln in (ROOT / "tests" / "newest-tools.txt").read_text().splitlines()
            if ln.strip() and not ln.startswith("#")}


REPOS = {"rclone": "rclone/rclone", "restic": "restic/restic", "borg": "borgbackup/borg", "kopia": "kopia/kopia"}


def _all_current(**over) -> dict:
    a = {REPOS[n]: json.dumps({"tag_name": ("" if n == "borg" else "v") + v}) for n, v in _tested().items()}
    a["pypi"] = json.dumps({"info": {"version": "8.2.8"}})
    return a | over


def test_upstream_all_current(tmp_path):
    rc, out = _upstream(tmp_path, _all_current())
    assert rc == 0 and len(out) == len(_tested()) + 1 and all(ln.startswith("✅") for ln in out), out


def test_upstream_sees_a_newer_tool_and_says_both_numbers(tmp_path):
    rc, out = _upstream(tmp_path, _all_current(**{"restic/restic": json.dumps({"tag_name": "v9.9.9"})}))
    restic = next(ln for ln in out if "restic" in ln)
    assert rc == 1 and restic.startswith("🆕") and "9.9.9" in restic and _tested()["restic"] in restic, out
    assert sum(ln.startswith("🆕") for ln in out) == 1


def test_upstream_tells_a_new_textual_major_from_a_minor(tmp_path):
    rc, out = _upstream(tmp_path / "major", _all_current(pypi=json.dumps({"info": {"version": "9.0.0"}})))
    assert rc == 1 and "new major" in out[-1] and "keep getting 8.x" in out[-1], out
    rc, out = _upstream(tmp_path / "minor", _all_current(pypi=json.dumps({"info": {"version": "8.3.0"}})))
    assert rc == 1 and "8.3.0" in out[-1] and "new major" not in out[-1] and "users get it already" in out[-1], out


def test_upstream_no_answer_or_a_strange_one_is_couldnt_ask_never_current(tmp_path):
    for i, bad in enumerate([None, "not json", json.dumps({"message": "API rate limit exceeded"}),
                             json.dumps({"tag_name": ""})]):
        rc, out = _upstream(tmp_path / str(i), _all_current(**{"kopia/kopia": bad}))
        kopia = next(ln for ln in out if "kopia" in ln)
        assert rc == 2 and kopia.startswith("❔"), (bad, out)
    rc, out = _upstream(tmp_path / "pypi", _all_current(pypi=None))
    assert rc == 2 and out[-1].startswith("❔ textual"), out


def test_upstream_a_newer_tool_is_still_said_when_another_couldnt_be_asked(tmp_path):
    rc, out = _upstream(tmp_path, _all_current(**{"restic/restic": json.dumps({"tag_name": "v9.9.9"}),
                                                   "kopia/kopia": None}))
    assert rc == 2 and any(ln.startswith("🆕 restic") for ln in out) and any(ln.startswith("❔ kopia") for ln in out)


def test_upstream_a_tool_it_doesnt_know_is_said(tmp_path):
    tools = (ROOT / "tests" / "newest-tools.txt").read_text() + "duplicacy 3.2.4 abc https://example.invalid/d\n"
    rc, out = _upstream(tmp_path, _all_current(), tools=tools)
    assert rc == 2 and any(ln.startswith("❔ duplicacy") and "REPO" in ln for ln in out), out


def test_upstream_knows_where_every_tested_tool_is_released():
    text = (ROOT / "tools" / "upstream-check.sh").read_text()
    for n in _tested():
        assert f"[{n}]=" in text, f"{n} is in tests/newest-tools.txt but tools/upstream-check.sh can't look it up"


def test_a_practice_run_sends_the_email_and_says_so(tmp_path):
    calls, body = _tell(tmp_path, PRACTICE="true", R_KEEP="skipped")
    assert calls == ["issue list", "issue create"] and "practice run" in body
    assert "switched on" not in body           # (the keep-on job doesn't run by hand: not a fault)


def test_the_weekly_run_that_couldnt_stay_on_says_what_to_press(tmp_path):
    _calls, body = _tell(tmp_path, R_KEEP="failure")
    assert "Enable workflow" in body


def test_the_upstream_step_passes_on_what_was_said_whatever_the_check_answered(tmp_path):
    step = next(s for s in _wf()["jobs"]["upstream"]["steps"] if s.get("id") == "look")
    for rc in (0, 1, 2):
        d = tmp_path / str(rc)
        (d / "tools").mkdir(parents=True)
        (d / "tools" / "upstream-check.sh").write_text(f'echo "🆕 restic 9.9.9 is out"\necho "❔ kopia: no"\nexit {rc}\n')
        out = d / "out"
        r = subprocess.run(GH_BASH + [step["run"]], cwd=d, env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(out)},
                           capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, (rc, r.stderr)
        assert "said<<EOF\n🆕 restic 9.9.9 is out\n❔ kopia: no\nEOF" in out.read_text(), (rc, out.read_text())
