"""Existing users only get changed job scripts / units through the one-time rewrite that a higher SETTINGS_FORMAT
asks for. When what this version writes changes (tools/job-fingerprint.py, a fixed sample setup) but the format
didn't go up, existing jobs would keep running the old files — this test says so before a release does."""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_job_files_changed_only_with_a_new_settings_format():
    r = subprocess.run([sys.executable, str(REPO / "tools" / "job-fingerprint.py")], capture_output=True, text=True,
                       timeout=300, cwd=REPO)
    assert r.returncode == 0, r.stderr[-2000:]
    stored = json.loads((REPO / "tests" / "job-fingerprint.json").read_text())
    line = r.stdout.strip().splitlines()[-1]
    fmt = int(line.split()[2])
    changed = line.split("changed: ", 1)[1]
    if fmt == stored["settings_format"]:
        assert changed == "none", (
            f"The job files this version writes changed ({changed}), but SETTINGS_FORMAT didn't: existing jobs would "
            "keep their old files. Raise SETTINGS_FORMAT in src/lib/01_paths_state.py (they're then rewritten once), "
            "or — if the change doesn't matter to existing jobs — say why in the changelog. Then run: "
            "python3 tools/job-fingerprint.py --write")
    else:
        assert fmt > stored["settings_format"], "SETTINGS_FORMAT went down?"
        assert changed == "none", ("SETTINGS_FORMAT was raised: store the new fingerprint with "
                                   "python3 tools/job-fingerprint.py --write")
