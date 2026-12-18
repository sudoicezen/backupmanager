"""Found behind the test wall (2026-12-17), where the runtime folder couldn't be written:
- a repository's login (cloud keys, an address with its password) went on restic's command line when its private file
  couldn't be written there;
- root's alerts in the outbox went out one per delivery run (tidying a spare copy failed, so the save "failed")."""
import json
import os
import subprocess
import uuid

from conftest import load_bm

BM = load_bm()


def _ctx(tmp_path, mark):
    return {"repo": f"rest:https://u:{mark}@h/x", "pass_file": str(tmp_path / "pw"), "sudo": False,
            "env": {"AWS_SECRET_ACCESS_KEY": mark, "RESTIC_CACHE_DIR": "/c"}, "flags": []}


def test_a_runtime_folder_that_cant_be_written_is_passed_over(tmp_path, monkeypatch):
    rt = tmp_path / "rt"
    rt.mkdir(mode=0o500)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(rt))
    mark = "SEK" + uuid.uuid4().hex          # (a name of its own: the fallback in /dev/shm is shared by every test)
    cmd = BM.restic_ctx_cmd(_ctx(tmp_path, mark), "snapshots")
    try:
        assert not any(mark in a for a in cmd), cmd
        f = cmd[cmd.index("restic-ctx") + 2]
        assert not f.startswith(str(rt)) and mark in open(f).read()
        assert oct(os.stat(f).st_mode & 0o777) == "0o600"
    finally:
        rt.chmod(0o700)
        for a in cmd:
            if a.endswith(".env") and "backupmanager-env" in a:
                os.unlink(a)


def test_a_login_with_nowhere_private_to_go_is_never_put_on_the_command_line(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "_private_env_file", lambda values: "")
    mark = "SEK" + uuid.uuid4().hex
    cmd = BM.restic_ctx_cmd(_ctx(tmp_path, mark), "snapshots")
    assert not any(mark in a for a in cmd) and "restic" not in cmd, cmd
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert r.returncode == 1 and "never goes on a command line" in r.stderr


def test_the_outbox_goes_on_when_its_spare_copy_cant_be_tidied(tmp_path, monkeypatch):
    rt = tmp_path / "rt"
    rt.mkdir()
    (rt / "backupmanager-outbox-seen.json").write_text("{}")
    rt.chmod(0o500)                              # (the spare copy is there and can't be removed)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(rt))
    monkeypatch.setattr(BM, "OUTBOX_BASE", tmp_path / "outbox")
    monkeypatch.setattr(BM, "OUTBOX_SEEN", tmp_path / "seen.json")
    box = BM.outbox_dir()
    box.mkdir(parents=True)
    sent = []
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: (
        sent.append(title), (k.get("report") or {}).update(sent=1), [])[2])
    monkeypatch.setattr(BM, "checkin_send", lambda *a: None)
    for i in (1, 2, 3):
        (box / f"n{i}.json").write_text(json.dumps({"title": f"T{i}", "color": 1, "detail": "x", "source": "s",
                                                    "kind": "backrest", "job": f"j{i}"}))
    try:
        assert BM.deliver_outbox({"backrest_jobs": [], "syncs": [], "replications": [], "notify": {}}) == 3
        assert sorted(sent) == ["T1", "T2", "T3"]
    finally:
        rt.chmod(0o700)
