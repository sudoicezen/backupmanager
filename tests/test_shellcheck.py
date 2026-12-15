"""ShellCheck (errors only) over every script backupmanager writes — the jobs' scripts as tools/job-fingerprint.py
renders them for a fixed sample setup — and the shell scripts that ship in tools/. The review of 2026-12-15 found
several quoting bugs in bash written inside Python strings (an apostrophe ending a quote, a nested quote losing a
backslash); this catches that kind before it ships."""
import shutil
import subprocess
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
    r = subprocess.run([SHELLCHECK, "-S", "error", "-f", "gcc", *map(str, scripts)], capture_output=True, text=True,
                       timeout=300)
    assert r.returncode == 0, "ShellCheck errors:\n" + r.stdout[-4000:]
