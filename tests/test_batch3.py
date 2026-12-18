"""Batch 3 (2026-12-17 on): the small findings about data, secrets, alerts and wrong information, each proven here."""
import os
import re
import subprocess

import pytest

from conftest import load_bm

BM = load_bm()
LOGINS = [("rest:https://alex:p@ss@nas:8000/repo", "p@ss"), ("rest:https://alex:s3cr:t@nas/r", "s3cr:t"),
          ("s3:https://KEY:se cret@s3.example.invalid/b", "se cret"), ("rest:https://alex:plain@nas/r", "plain")]


def _fn(text: str, name: str) -> str:
    """One bash function, as the script has it."""
    m = re.search(rf"(?ms)^{name}\(\) \{{.*?^\}}\n", text) or re.search(rf"(?m)^{name}\(\) \{{.*\}};?[^\n]*\n", text)
    assert m, f"{name} isn't in the script"
    return m.group(0)


@pytest.mark.parametrize("addr,pw", LOGINS)
def test_a_password_with_an_at_sign_never_shows_in_a_jobs_alerts(addr, pw):
    """r2-backrest-7: the job scripts hid a login up to the FIRST @: of "p@ss" the "ss" went into root's log and every alert."""
    fn = _fn(BM.SOURCES_BASH, "bm_hide_login")
    out = subprocess.run(["bash", "-c", fn + 'bm_hide_login "$1"', "x", addr], capture_output=True, text=True).stdout
    assert pw not in out and pw.split("@")[-1] not in out.split("***@")[0] and "***@nas" in out or "***@s3." in out, out
    assert not re.search(r"(?:p@)?ss@|cr:t|se cret|plain", out), out
    from test_screens import _br_plan
    br = BM.br_script(dict(_br_plan("p", addr)))
    out = subprocess.run(["bash", "-c", _fn(br, "repo_show") + "repo_show"], capture_output=True, text=True,
                         env={**os.environ, "RESTIC_REPOSITORY": addr}).stdout.strip()
    assert out.endswith(addr.split("@")[-1]) and pw not in out and "alex" not in out and "KEY" not in out, out


def test_a_repositorys_password_is_never_on_the_screen(monkeypatch):
    """r2-backrest-8, r2-app-b-10: 📍 Choose… listed repositories with their password in the address, and saving a job showed it
    in the status line, the notices and the questions."""
    import asyncio
    addr = "rest:https://alex:Hunter2pw@nas:8000/repo"

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause(0.3)
            shown = []
            monkeypatch.setattr(app, "_known_repos", lambda kind: [{"repo": addr, "password_file": "", "used_by": "docs"}])
            monkeypatch.setattr(app, "_menu_fns", lambda title, items: shown.extend(t for t, _f in items))
            app._pick_backup_location("restic", "docs", lambda *a: None)
            assert any("nas:8000/repo" in t for t in shown) and not any("Hunter2pw" in t for t in shown), shown
            said = []
            monkeypatch.setattr(app, "set_status", lambda t: said.append(t))
            monkeypatch.setattr(app, "notify", lambda t, **k: said.append(t))
            monkeypatch.setattr(app, "push_screen", lambda scr, cb=None: said.append(str(getattr(scr, "fields", scr))))
            for state in ("exists", "badpass", "missing", "error", "skipped"):
                monkeypatch.setattr(app, "_probe_worker", lambda k, r, p, e, done, pre, st=state: done(st, f"restic says: {addr} is busy"))
                app._check_repo_then("restic", "restic", addr, "pw", True, state == "missing", lambda *a: None, said.append)
            assert said and not [t for t in said if "Hunter2pw" in t], [t for t in said if "Hunter2pw" in t]
    asyncio.run(go())


def test_reissued_devices_never_share_a_config_file(monkeypatch, tmp_path):
    """r2-wireguard-remote-8: two devices of a taken-over server, named by comments without Latin letters, were both re-issued
    into wg0-.conf - the second overwrote the first one's config and private key."""
    import asyncio
    import itertools
    monkeypatch.setattr(BM, "WG_CLIENT_DIR", tmp_path / "clients")
    keys = itertools.count(1)
    monkeypatch.setattr(BM, "wg_genkey", lambda: (f"PRIV{next(keys)}", "PUB"))
    monkeypatch.setattr(BM, "apply_wg_tunnel", lambda t, *a: (True, "ok"))
    monkeypatch.setattr(BM, "wg_iface_up", lambda n: False)
    monkeypatch.setattr(BM, "wg_client_conf", lambda t, p, priv, ep, r: f"[Interface]\nPrivateKey = {priv}\n")
    t = {"name": "wg0", "peers": [{"name": "дом", "public_key": "a", "ip": "10.8.0.2", "allowed_ips": "10.8.0.2/32"}, {"name": "пам", "public_key": "b", "ip": "10.8.0.3", "allowed_ips": "10.8.0.3/32"}]}

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause(0.3)
            app.state["wg_tunnels"] = [t]
            monkeypatch.setattr(app, "_prime_sudo", lambda: True)
            for name in ("refresh_wg_page", "_wg_peer_show", "_result"):
                monkeypatch.setattr(app, name, lambda *a, **k: None)
            monkeypatch.setattr(app, "push_screen", lambda scr, cb=None: cb({"route": "lan", "endpoint": "vpn.example.invalid:51820", "dns": ""}))
            for p in t["peers"]:
                app._wg_peer_reissue(t, p)
            app.state["wg_tunnels"] = []
    asyncio.run(go())
    a, b = (BM.Path(p["conf_file"]) for p in t["peers"])
    assert a != b and a.read_text().count("PRIV1") == 1 and b.read_text().count("PRIV2") == 1, (a, b)


def test_a_restore_where_it_was_leaves_a_folder_you_closed_closed(tmp_path):
    """r2-kit-6: restic gives the folders it brings files back into the backup's permissions: a folder made private (700)
    after the backup was open (775) again after the app's own restore to the original place."""
    import shutil
    if not shutil.which("restic"):
        pytest.skip("needs restic")
    top = tmp_path / "home/docs"
    (top / "sub").mkdir(parents=True)
    (top / "f").write_text("f")
    (top / "sub/g").write_text("g")
    for d in (top, top / "sub"):
        d.chmod(0o775)
    env = {**os.environ, "RESTIC_PASSWORD": "t", "RESTIC_REPOSITORY": str(tmp_path / "repo")}
    for c in (["init"], ["backup", str(top)]):
        subprocess.run(["restic", "-q", *c], env=env, check=True, capture_output=True, timeout=120)
    restore = ["restic", "restore", "latest", "--target", "/", "--include", str(top)]

    def closed_then_restored(cmd):
        for d in (top, top / "sub"):
            d.chmod(0o700)
        (top / "sub/g").unlink()
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0 and (top / "sub/g").read_text() == "g", r
        return [oct(d.stat().st_mode & 0o777) for d in (top, top / "sub")]

    assert closed_then_restored(restore) == ["0o775", "0o775"]       # (restic by itself: why this is needed)
    assert closed_then_restored(BM.restore_on_disk(restore, [str(top)])) == ["0o700", "0o700"]


def test_sambas_settings_never_lie_around_readable_by_everyone(monkeypatch, tmp_path):
    """r2-shares-8: smb.conf, readable by root only on purpose, was copied to /tmp readable by everyone (0644) and put back as
    0644; "Stop sharing?" made its copies before asking, and Cancel left them in /tmp."""
    import glob
    import tempfile
    from test_round8_remote_app import _bare
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "t"))
    (tmp_path / "t").mkdir()
    conf = tmp_path / "smb.conf"
    conf.write_text("[global]\n")
    conf.chmod(0o600)
    monkeypatch.setattr(BM, "SMB_CONF", conf)
    monkeypatch.setattr(BM, "smb_validate", lambda *a: (True, ""))
    monkeypatch.setattr(BM, "read_bytes_maybe_root", lambda p: b"[global]\n")
    left = lambda: glob.glob(str(tmp_path / "t/backupmanager-*"))      # noqa: E731
    assert os.stat(BM.write_temp("secret")).st_mode & 0o777 == 0o600
    for f in left():
        os.unlink(f)
    app = _bare(monkeypatch)
    sh = {"name": "x", "path": "/srv/share", "users": ["alex"], "guest": True}
    steps, tmps, err = app._smb_apply_plan([sh], sh, False, False, "")
    assert not err and ["sudo", "install", "-D", "-m", "600", tmps[0], str(conf)] in steps, steps
    for t in tmps:
        os.unlink(t)
    monkeypatch.setattr(app, "_confirm", lambda *a, **k: None)      # (Cancel: what it would do never happens)
    app._smb_remove({"name": "x", "path": "/srv/share"})
    ex = {"path": "/srv/x", "clients": "*"}
    app.state["nfs_exports"] = [ex]
    monkeypatch.setattr(app, "_nfs_selected", lambda: ex)
    app._handle_nfs_button("btn-nfs-del")
    assert left() == []


def test_undo_hardening_stays_undone_when_a_later_try_was_waiting(tmp_path):
    """r2-ssh-firewall-4: a confirmed hardening, a second try not confirmed (its test login failed), then Undo Hardening within
    the two minutes: the second try's waiting undo put the FIRST hardening back afterwards — passwords off, no record of it."""
    import shutil
    if not shutil.which("unshare") or not shutil.which("ssh"):
        pytest.skip("needs unshare and ssh")
    b = tmp_path
    for d in ("bin", "etc/sshd_config.d", "state"):
        (b / d).mkdir(parents=True)
    (b / "etc/sshd_config").write_text("Include /etc/ssh/sshd_config.d/*.conf\n")
    (b / "bin/sshd").write_text("#!/bin/sh\nexit 0\n")
    (b / "bin/systemctl").write_text("#!/bin/sh\nexit 0\n")
    (b / "bin/systemd-run").write_text("#!/bin/sh\nexit 1\n")
    for f in (b / "bin").iterdir():
        f.chmod(0o755)
    (b / "helper.sh").write_text(BM.SSHD_HELPER_SCRIPT)
    (b / "a.conf").write_text("PasswordAuthentication no\n")
    (b / "b.conf").write_text("PasswordAuthentication no\nMaxAuthTries 3\n")
    tok = f"t{os.getpid()}"
    env = {**os.environ, "PATH": f"{b}/bin:{os.environ['PATH']}", "BACKUPMANAGER_SSH_ETC": str(b / "etc"),
           "BACKUPMANAGER_STATE_DIR": str(b / "state")}
    confirm = f"/tmp/backupmanager-ssh-confirm-{tok}a"
    try:
        go = f'''H={b}/helper.sh
sh $H apply {b}/a.conf {tok}a 600 | grep -E "ERROR|APPLIED"; touch {confirm}; sleep 2.5
sh $H apply {b}/b.conf {tok}b 3 | grep -E "ERROR|APPLIED"
sh $H remove | grep -E "ERROR|REMOVED"; sleep 5; ls {b}/etc/sshd_config.d; ls {b}/state | grep restore- || echo "no undo waiting"'''
        r = subprocess.run(["unshare", "-r", "sh", "-c", go], env=env, capture_output=True, text=True, timeout=60)
        if "unshare" in r.stderr:
            pytest.skip("no private namespaces here: " + r.stderr[-200:])
        out = r.stdout.splitlines()
        assert out[:2] == ["APPLIED=yes", "APPLIED=yes"] and out[2].startswith("REMOVED=yes"), r
        assert "01-backupmanager-hardening.conf" not in out and out[-1] == "no undo waiting", r
    finally:
        for t in ("a", "b"):
            with __import__("contextlib").suppress(OSError):
                os.unlink(f"/tmp/backupmanager-ssh-confirm-{tok}{t}")


def test_the_self_test_changes_nothing(tmp_path):
    """r2-state-updates-2: --self-test ("see whether it works here before installing it") replaced your installed copy and the one
    the timers run, wrote the launcher and the alert helper and added a PATH block to ~/.bashrc."""
    import sys
    home = tmp_path / "h"
    (home / ".local/bin").mkdir(parents=True)
    (home / ".config/backupmanager").mkdir(parents=True)
    (home / ".local/bin/backupmanager.py").write_text("# the installed one\n")
    (home / ".bashrc").write_text("# mine\n")
    (home / ".config/backupmanager/state.json").write_text('{"cfgbak_jobs": [{"name": "c", "schedule": "daily"}]}')
    before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_CURRENT_TEST", "CI")}
    from conftest import ROOT
    r = subprocess.run([sys.executable, str(ROOT / "backupmanager.py"), "--self-test"], cwd=home, env={**env, "HOME": str(home)},
                       capture_output=True, text=True, timeout=500)
    assert "page(s) opened" in r.stdout, (r.stdout[-1500:], r.stderr[-1500:])
    after = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    mine = lambda p: not str(p.relative_to(home)).startswith((".cache/", ".local/share/containers/", ".config/cni/"))      # noqa: E731
    changed = sorted(str(p.relative_to(home)) for p in after.keys() | before.keys() if mine(p) and before.get(p) != after.get(p))
    assert changed == [], changed


@pytest.mark.parametrize("hold", [None, "", "x"])
def test_an_empty_hold_percentage_never_turns_the_ransomware_stop_off(hold):
    """r2-sync-3-11: change_hold_pct null or "" (a hand edit, an imported config) became 0 — the hold for a two-way sync where many
    files changed at once was off, without a word. And a check's percent "" read 0% of the data, "x" crashed every check script."""
    job = {"id": "b3hold", "label": "s", "source": "/srv/a", "dest": "/srv/b", "mode": "bisync", "tool": "rclone", "trigger": "manual",
           "change_hold_pct": hold}
    st = {"syncs": [job], "sync_change_hold_pct": 25}
    assert re.search(r"local MC_PCT=25 ", BM.render_sync_script(st, job))
    assert re.search(r"local MC_PCT=30 ", BM.render_sync_script({"syncs": [job]}, job))
    assert "local MC_PCT=0 " in BM.render_sync_script(st, {**job, "change_hold_pct": 0})      # (turned off on purpose stays off)
    chk = BM.check_script("restic", {"name": "j", "repo": "/r", "check": {"enabled": True, "percent": hold}}, {})
    assert "5%" in chk and "0%" not in chk, chk[:400]


def test_saving_a_copy_of_a_missing_file_never_makes_it_one_the_app_made(monkeypatch):
    """r2-app-b-2: 💾 "save a copy of everything" while you had no crontab yet noted it as "made by backupmanager". Later, after
    you made your own and the app added a line, "Put back the ORIGINAL" emptied it — your own lines too."""
    import uuid
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    f = BM.HOME / f"b3-{uuid.uuid4().hex}.conf"
    BM.fh_keep(str(f), "saved by you", only_look=True)
    assert str(f) not in BM.fh_load()["files"]
    f.write_text("my own line\n")
    BM.fh_keep(str(f), "a sync line added", "my own line\nthe app's line\n")
    assert BM.fh_original_data(str(f)) == (b"my own line\n", "copies folder")


def test_a_plan_merged_into_another_isnt_brought_back_by_undo_and_goes_with_all_its_files(monkeypatch, tmp_path):
    """r2-backrest-6: the activity log's Undo brought back a plan merged into another one — two timers on one history; removing it
    then deleted the password file the merged plan's destination uses. r2-backrest-9: removing a merged plan left every other
    destination's password and cloud-key files in root's folder."""
    import json as _json
    b = {"name": "b", "plan_id": "b", "uri": "/srv/repo-b", "paths": ["/srv/b"], "tags": ["plan:b"]}
    a = {"name": "a", "plan_id": "a", "uri": "/srv/repo-a", "paths": ["/srv/a"], "tags": ["plan:a"], "merged_plans": [dict(b)]}
    snap = tmp_path / "before.json"
    snap.write_text(_json.dumps({"backrest_jobs": [a, b]}))
    st = {"backrest_jobs": [a]}
    ok, why = BM.activity_undo_entry(st, {"path": str(snap), "key": "backrest_jobs", "id": BM._act_ident(BM._act_clean(b)),
                                          "change": "removed"})
    assert not ok and len(st["backrest_jobs"]) == 1 and "merged into" in why, why
    gone = []
    monkeypatch.setattr(BM, "trash_save", lambda kind, job, files, units: gone.append(("kept", [str(f) for f in files])))
    monkeypatch.setattr(BM, "root_systemctl", lambda *x, **k: (True, ""))
    monkeypatch.setattr(BM, "remove_job_side_files", lambda *x, **k: None)
    monkeypatch.setattr(BM.subprocess, "run", lambda c, **k: gone.append(("rm", list(c))) or subprocess.CompletedProcess(c, 0, "", ""))
    BM.remove_br_job(a)
    rm = next(c for w, c in gone if w == "rm" and "rm" in c)
    kept = next(c for w, c in gone if w == "kept")
    for n in ("a", "b"):
        for x in (".pass", ".env"):
            assert f"{BM.BR_SECRET_DIR / n}{x}" in rm and f"{BM.BR_SECRET_DIR / n}{x}" in kept, (n, x, rm)
