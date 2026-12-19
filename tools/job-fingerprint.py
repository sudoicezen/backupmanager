#!/usr/bin/env python3
"""backupmanager: a fingerprint of the job files this version writes, for one fixed sample setup.

Existing users only get a change to their job scripts / units when their settings are asked to be rewritten — and
that only happens when SETTINGS_FORMAT goes up (src/lib/01_paths_state.py). tests/test_job_fingerprint.py compares
this fingerprint with tests/job-fingerprint.json and fails when the files changed but the format didn't.

    python3 tools/job-fingerprint.py           print the fingerprint (and which files differ from the stored one)
    python3 tools/job-fingerprint.py --write   store it (after raising SETTINGS_FORMAT — or deciding a change doesn't
                                               matter to existing users, and saying why in the changelog)

The output is made the same on every computer: a fixed HOME, user, host, tool paths, and no version or date."""
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
STORED = REPO / "tests" / "job-fingerprint.json"


def render() -> dict[str, str]:
    home = tempfile.mkdtemp(prefix="bm-fingerprint-")
    os.environ.update(HOME=home, USER="alex", LOGNAME="alex")
    os.getuid = lambda: 1000            # noqa: E731
    os.getgid = lambda: 1000            # noqa: E731
    os.geteuid = lambda: 1000           # noqa: E731
    socket.gethostname = lambda: "homeserver"
    import pwd    # (uid 1000 is someone else on each computer — or nobody: always "alex" here)
    fake = pwd.struct_passwd(("alex", "x", 1000, 1000, "", "/home/alex", "/bin/bash"))
    pwd.getpwuid = lambda uid: fake
    pwd.getpwnam = lambda name: fake
    pwd.getpwall = lambda: [fake]
    import grp    # (and alex's own group: whether it's shared changes root's outbox lines)
    fake_g = grp.struct_group(("alex", "x", 1000, []))
    grp.getgrgid = lambda gid: fake_g
    shutil.which = lambda name, *a, **k: f"/usr/bin/{name}"
    isdir = os.path.isdir               # (the sample's /data: on some computers there is one)
    os.path.isdir = lambda p: False if str(p) == "/data" else isdir(p)
    sys.argv = ["x", "--bootstrapped"]
    import importlib.util
    spec = importlib.util.spec_from_file_location("bm_fp", REPO / "backupmanager.py")
    bm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bm)
    bm.run_systemctl_user = lambda *a, **k: (True, "")
    real_run = bm.subprocess.run
    bm.subprocess.run = lambda cmd, *a, **k: bm.subprocess.CompletedProcess(cmd, 1, "", "") \
        if os.path.basename(str((cmd or [""])[0])) in ("sudo", "systemctl", "rclone", "ssh", "zfs", "zpool", "virsh",   # (no installed tool
                                                         "restic", "borg", "kopia", "rsync", "tar", "zstd", "gpg") \
        else real_run(cmd, *a, **k)
    src, pw = f"{home}/data", f"{home}/pw"
    os.makedirs(src)
    Path(pw).write_text("x\n")
    vm = [{"type": "vm", "vm": "web", "mode": "snapshot", "folder": f"{home}/vmdefs"}]
    keep = {"keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6, "schedule": "daily"}
    restic = {"name": "fp-sample", "repo": f"{home}/repo", "source": src, "sources": [src], "password_file": pw,
              "check": {"schedule": "weekly", "percent": 5}, "drill": {"schedule": "monthly"}, "pre_steps": vm, **keep}
    engines = [{"name": f"fp-sample-{e}", "engine": e, "repo": f"{home}/{e}", "source": src, "sources": [src],
                "password_file": pw, **keep} for e in ("borg", "kopia", "tar")]
    plan = {"name": "fp-sample-plan", "plan_id": "fp-sample-plan", "uri": "/srv/r", "paths": ["/srv/data"], "host": "homeserver",
            "tags": ["created-by:x", "plan:fp-sample-plan"], "schedule": "daily", "keep": {"keep-daily": 7}, "pre_steps": vm}
    syncs = [{"id": f"fp-sample-{t}", "label": t, "source": src, "dest": f"nas:{t}", "mode": m, "trigger": t, "interval": 15,
              "tool": "rclone"} for t, m in (("manual", "oneway"), ("cron-user", "bisync"), ("cron-root", "oneway"),
                                              ("realtime", "bisync"))]
    # (root's syncs you agreed may read your folders: their reading commands go through a layer of root's own, plain and from a snapshot)
    syncs += [{"id": f"fp-sample-agreed-{t}{'-view' if v else ''}", "label": "agreed", "source": src, "dest": "/srv/copy", "mode": "oneway", "trigger": "cron-root",
               "interval": 15, "tool": t, "root_reads_user": True, "snap_view": v} for t, v in (("rclone", True), ("rsync", False))]
    reps = [{"name": f"fp-sample-r{fs}", "fs": fs, "source": "tank/data" if fs == "zfs" else "/data", "target": "b/data",
             "host": "nas", "user": "alex", "keep": 7, "schedule": "daily"} for fs in ("zfs", "btrfs")]
    snaps = [{"name": f"fp-sample-n{fs}", "fs": fs, "target": "tank/data" if fs == "zfs" else "/data", "schedule": "hourly",
              "keep": 24, "dest_dir": "/.snapshots"} for fs in ("zfs", "btrfs")]
    state = {"restic_jobs": [restic], "backup_jobs": engines, "backrest_jobs": [plan], "syncs": syncs,
             "replications": reps, "snapshot_jobs": snaps}
    out: dict[str, str] = {}
    try:
        _collect(bm, out, state, restic, engines, plan, syncs, reps, snaps, vm)
    finally:
        shutil.rmtree(home, ignore_errors=True)
    version = re.escape(bm.APP_VERSION)

    def norm(t: str) -> str:
        t = t.replace(home, "/home/alex")
        t = re.sub(version, "VERSION", t)
        t = re.sub(r"\b20\d\d\.\d\d\.\d\d\.\d+\b", "VERSION", t)   # (any version: comments name older ones)
        t = re.sub(r"\b[0-9a-f]{32}\b", "ID", t)                 # (breadcrumb ids: random)
        t = re.sub(r"--main-[0-9a-f]{12}\.config", "--main-HASH.config", t)   # (from the HOME path)
        return re.sub(r"\d{4}-\d\d-\d\d[ T_]\d\d[:\d]*", "DATE", t)
    return {k: norm(v) for k, v in out.items()}, bm.SETTINGS_FORMAT


def add_job(out: dict, name: str, script: str, helpers: dict | None = None) -> None:
    """A job's script under `name`, and each of its helper files (one value per line, beside the script) under
    `name.<kind>` — for jobs rendered here without being written (files written into SCRIPTS_DIR are found by _collect)."""
    out[name] = script
    for kind, text in (helpers or {}).items():
        out[f"{name}.{kind}"] = text


def _is_helper(p: Path) -> bool:
    """A job's helper file: written beside its script, same name with another ending (bm.helper_path)."""
    return p.suffix not in (".sh", ".service", ".timer", ".py", ".path") and "." in p.name and \
        p.with_name(p.name.rsplit(".", 1)[0] + ".sh").is_file()


def _collect(bm, out, state, restic, engines, plan, syncs, reps, snaps, vm) -> None:
    bm.generate_restic_backup_files(restic, state)
    for j in engines:
        bm.generate_engine_backup_files(j, state)
    for kind, j in [("restic", restic)] + [(e["engine"], e) for e in engines]:
        out[f"check-{kind}"] = bm.check_script(kind, j, state)
    for d in (bm.SCRIPTS_DIR, bm.SYSTEMD_USER_DIR):
        for p in sorted(Path(d).rglob("*")) if Path(d).is_dir() else []:
            if p.is_file() and (p.suffix in (".sh", ".service", ".timer", ".py", ".path") or _is_helper(p)):
                out[f"{d.name}/{p.relative_to(d)}"] = p.read_text(errors="replace")
    for j in syncs:
        add_job(out, j["id"].replace("fp-sample-", "sync-"), bm.render_sync_script(state, j), bm.sync_helper_files(state, j))
    out["backrest"] = bm.br_script(plan)
    out["backrest-drill"] = bm.br_drill_script(plan)
    for j in reps:
        out[f"replication-{j['fs']}"] = bm.rep_script(j)
    for j in snaps:
        out[f"snapshot-{j['fs']}"] = bm._snapshot_script(j)
    out["pre-steps"] = bm.pre_hook_script(vm + [{"type": "command", "command": "echo hi"}], "docker")
    out["disk-health"] = bm.disk_health_script(state)
    out["restore-kit"] = bm.RESTORE_KIT_SH
    out["outbox-units"] = "\n".join(bm.outbox_units())


def fingerprint() -> tuple[dict, int]:
    texts, fmt = render()
    return {k: hashlib.sha256(v.encode()).hexdigest()[:16] for k, v in sorted(texts.items())}, fmt


if __name__ == "__main__":
    write = "--write" in sys.argv          # (read first: loading the app sets sys.argv)
    files, fmt = fingerprint()
    old = json.loads(STORED.read_text()) if STORED.exists() else {"files": {}}
    changed = sorted(k for k in set(files) | set(old["files"]) if files.get(k) != old["files"].get(k))
    print(f"settings format {fmt} (stored: {old.get('settings_format')}); {len(files)} files; changed: "
          + (", ".join(changed) or "none"))
    if write:
        STORED.write_text(json.dumps({"settings_format": fmt, "files": files}, indent=1, sort_keys=True) + "\n")
        print(f"written to {STORED.relative_to(REPO)}")
