"""ShellCheck (errors only) over every script backupmanager writes — the jobs' scripts as tools/job-fingerprint.py
renders them for a fixed sample setup — and the shell scripts that ship in tools/. The review of 2026-12-15 found
several quoting bugs in bash written inside Python strings (an apostrophe ending a quote, a nested quote losing a
backslash); this catches that kind before it ships."""
import shutil
import subprocess
import types
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHELLCHECK = shutil.which("shellcheck") or str(Path(sys.executable).with_name("shellcheck"))

RENDER = r"""
import importlib.util, pathlib, sys
sys.argv = ["x"]
spec = importlib.util.spec_from_file_location("jf", sys.argv[0] if False else %r)
jf = importlib.util.module_from_spec(spec); spec.loader.exec_module(jf)
files, _fmt = jf.render()
out = pathlib.Path(%r)
for name, text in files.items():
    first = text.splitlines()[0] if text else ""
    if first.startswith("#!") and ("bash" in first or first.endswith("/sh")):
        (out / (name.replace("/", "__") + ".sh")).write_text(text)
"""


# (and the warnings that are bugs in a backup script, whatever their level — none today, none ever: see _problems)
RISKY = "SC2115,SC2164,SC2064,SC2068,SC2145,SC2206,SC2207,SC2069,SC2045,SC2216,SC2233,SC2295"


def _problems(scripts):
    """One ShellCheck pass over each script (two passes of all of them took ~600 s): (its errors, the risky warnings)."""
    lines = _each(["-S", "style", "-f", "gcc"], scripts).stdout.splitlines()
    return ([x for x in lines if ": error: " in x],
            [x for x in lines if any(f"[{c}]" in x for c in RISKY.split(","))])


def _each(flags, scripts):
    """ShellCheck over each script, one at a time (2026-12-21: all of them in one call took ~300 s, twice — the whole
    test past its 600 s on a busy computer; the time limit is only against a hang). Never several at once: each takes up to
    ~1.8 GB on the big generated scripts, and three of them with the other workers ran a 15 GB computer out of memory —
    a test worker was killed (2026-12-22). (exit code, what it said)."""
    rs = [subprocess.run([SHELLCHECK, *flags, str(f)], capture_output=True, text=True, timeout=600) for f in scripts]
    return types.SimpleNamespace(returncode=max(x.returncode for x in rs), stdout="".join(x.stdout for x in rs))


@pytest.mark.timeout(1800)   # (only against a hang: ShellCheck on the big generated scripts takes minutes)
def test_generated_and_shipped_scripts_pass_shellcheck(tmp_path):
    if not Path(SHELLCHECK).exists():
        pytest.skip("shellcheck isn't installed (pip install -r tests/requirements.txt)")
    # (rendered in a process of its own: the renderer fakes the user and host for the whole process)
    r = subprocess.run([sys.executable, "-c", RENDER % (str(ROOT / "tools" / "job-fingerprint.py"), str(tmp_path))],
                       capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert r.returncode == 0, r.stderr[-2000:]
    # (and scripts the sample setup doesn't make: rest-server's setup, syncs to another computer)
    from conftest import load_bm
    bm = load_bm()
    extra = {"rest-server-setup": bm.rest_server_setup_sh("alex", "/srv/restic", 8000, True)}
    for tool, dest in (("rsync", "alex@nas:backups/it's here"), ("rclone", "nas:backups/photos")):
        for mode in ("oneway", "copy"):
            job = {"id": f"sc-{tool}-{mode}", "label": "sc", "source": "/srv/a b", "dest": dest, "mode": mode,
                   "trigger": "manual", "tool": tool}
            extra[f"sync-{tool}-{mode}"] = bm.render_sync_script({"syncs": [job]}, job)
    for name, text in extra.items():
        (tmp_path / f"{name}.sh").write_text(text)
    scripts = sorted(tmp_path.glob("*.sh")) + sorted((ROOT / "tools").glob("*.sh"))
    assert len(scripts) >= 20, [p.name for p in scripts]
    # (and the warnings that are bugs in a backup script, whatever their level — none today, none ever: rm -rf "$X/"
    # with X empty (SC2115), a cd that fails and carries on (SC2164), a trap expanded too early (SC2064), "$@"/arrays
    # unquoted or split (SC2068, SC2145, SC2206, SC2207), redirections in the wrong order (SC2069), looping over ls
    # (SC2045), a variable with a path in ${x#…} unquoted (SC2295). Style warnings stay off: generated code has
    # deliberate constants and split flag lists.)
    errors, found = _problems(scripts)
    assert not found, "\n".join(found)[-3000:]
    assert not errors, "ShellCheck errors:\n" + "\n".join(errors)[-4000:]


def test_the_one_pass_still_finds_errors_and_risky_warnings(tmp_path):
    """The pass was made one (2026-12-21): it must still see a syntax error and a risky warning (a cd carried on past)."""
    (tmp_path / "a.sh").write_text('#!/bin/bash\ncd /nowhere\nrm -rf "$X/"\n')
    (tmp_path / "b.sh").write_text("#!/bin/bash\necho $((\n")
    (tmp_path / "c.sh").write_text('#!/bin/bash\necho "fine"\n')
    errors, found = _problems(sorted(tmp_path.glob("*.sh")))
    assert any("b.sh" in x for x in errors) and not any("a.sh" in x or "c.sh" in x for x in errors), errors
    assert {c for c in ("SC2164", "SC2115") if any(c in x for x in found)} == {"SC2164", "SC2115"}, found
