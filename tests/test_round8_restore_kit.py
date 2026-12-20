"""Review round 8: the standalone restore script, run — whole on a pretend computer, or its own helper on made-up settings."""
import hashlib
import json
import os
import pty
import re
import select
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()
KIT = BM.RESTORE_KIT_SH


def _needs(*tools):
    for t in tools:
        if not shutil.which(t):
            pytest.skip(f"needs {t}")


def _helper(tmp_path, st, host="pc"):
    """The script's own helper (what it calls D): D("check", KEY) → its lines."""
    home, x, b = tmp_path / "home", tmp_path / "w/x", tmp_path / "sbin"
    for d in (home, x / "files", b):
        d.mkdir(parents=True, exist_ok=True)
    for n in ("h.py", "d.py"):
        (x.parent / n).write_text(KIT.split(f"cat > \"$WORK/{n}\" <<'PY'\n", 1)[1].split("\nPY\n", 1)[0] + "\n")
    (b / "sudo").write_text('#!/bin/bash\nexec "$@"\n')
    (b / "sudo").chmod(0o755)
    (x / "files/0").write_text(json.dumps(st))
    (x / "manifest.json").write_text(json.dumps({"home": str(home), "hostname": host, "files": [
        {"cat": "app", "path": str(home / ".config/backupmanager/state.json"), "member": "files/0"}]}))

    def D(*a, prog="d.py", ok=True, pre=(), **env):
        e = {**os.environ, "HOME": str(home), "PATH": f"{b}:{os.environ['PATH']}", "KIT_STAMP": "S", "RCLONE_CONFIG": str(home / "none.conf"), **env}
        r = subprocess.run([*pre, "python3", str(x.parent / prog), str(x), *a], env=e, capture_output=True, timeout=200)
        assert not ok or r.returncode == 0, (r.stdout + r.stderr).decode(errors="replace")[-3000:]
        return r.stdout.decode(errors="replace").splitlines()
    return D


class _Computer:
    """A home, a config backup and stand-ins for everything that would touch this computer; they write down what they were asked."""

    def __init__(s, tmp_path, st, units=(), fstab=None, fstab_now="", old_home=None, files=()):
        s.tmp, s.home, s.bin, s.fstab = tmp_path, tmp_path / "home", tmp_path / "bin", tmp_path / "fstab-here"
        x = tmp_path / "arch"
        for d in (s.home, s.bin, x / "files/root/etc"):
            d.mkdir(parents=True)
        s.stub("systemctl", 'case "$*" in *is-enabled*) exit 1;; esac')
        s.stub("sudo", 'exec "$@"', log=False)
        s.stub("mountpoint", "exit 1", log=False)
        for n in ("loginctl", "mount", "inotifywait", "apt-get", "dnf", "pacman", "zypper", "apk", "curl"):
            s.stub(n)
        s.stub("crontab", f'if [ "$1" = -l ]; then cat {tmp_path}/tab 2>/dev/null || {{ echo "no crontab for x" >&2; exit 1; }}; else cat > {tmp_path}/tab; fi', log=False)
        old_home = old_home or str(s.home)
        man = {"home": old_home, "hostname": "pc", "files": []}
        rows = [("app", "~/.config/backupmanager/state.json", json.dumps(st), None), *files,
                *(("units", f"~/.config/systemd/user/{u}", "[Unit]\n", u) for u in units)]
        for i, (cat, p, text, unit) in enumerate(rows):
            (x / f"files/{i}").write_text(text)
            man["files"].append({"cat": cat, "path": p, "member": f"files/{i}", "mode": 0o600, "sha256": hashlib.sha256(text.encode()).hexdigest(),
                                 "unit": unit, "enabled": "enabled" if unit else None, "root": False})
        if fstab is not None:
            (x / "files/root/etc/fstab").write_text(fstab)
        s.fstab.write_text(fstab_now)
        (x / "manifest.json").write_text(json.dumps(man))
        s.archive = tmp_path / "a.tar.gz"
        with tarfile.open(s.archive, "w:gz") as t:
            t.add(x, arcname=".")
        s.kit = tmp_path / "kit.sh"
        s.kit.write_text(KIT.replace("/etc/fstab", str(s.fstab)))
        s.env = {**os.environ, "HOME": str(s.home), "PATH": f"{s.bin}:{os.environ['PATH']}", "RCLONE_CONFIG": str(s.home / "none.conf"), "LC_ALL": "C.UTF-8"}

    def stub(s, name, body="", log=True):
        (s.bin / name).write_text("#!/bin/bash\n" + (f'echo "{name} $*" >> {s.tmp}/asked\n' if log else "") + body + "\nexit 0\n")
        (s.bin / name).chmod(0o755)

    def asked(s):
        return (s.tmp / "asked").read_text() if (s.tmp / "asked").exists() else ""

    def run(s, *a):
        return subprocess.run(["bash", str(s.kit), *a, str(s.archive)], env=s.env, capture_output=True, text=True, timeout=200,
                              stdin=subprocess.DEVNULL, start_new_session=True)      # (no terminal to ask anything on)

    def talk(s, *answers, rest="y"):
        """In a terminal: answers = [(part of the question, what's typed)…], in order; every other [Y/n] question gets `rest`."""
        fd, inner = pty.openpty()
        p = subprocess.Popen(["bash", "-c", 'exec <"$0" >"$0" 2>&1; exec bash "$@"', os.ttyname(inner), str(s.kit), str(s.archive)], env=s.env, start_new_session=True)
        out, seen, todo, end = "", 0, list(answers), time.time() + 80
        try:
            while time.time() < end:
                gone = p.poll() is not None       # (asked before reading: nothing it said last is missed)
                if select.select([fd], [], [], 0.3)[0]:
                    out += os.read(fd, 65536).decode(errors="replace")
                elif gone:
                    break
                tail = out[seen:]
                if todo and todo[0][0] in tail and tail.rstrip(" ").endswith(("]", ":")):
                    key = todo.pop(0)[1]
                elif re.search(r"\[[Yy]/[Nn]\] $", tail):
                    key = rest
                else:
                    continue
                seen = len(out)
                os.write(fd, key.encode() if key == "\x04" else key.encode() + b"\n")
        finally:
            if time.time() >= end:
                p.kill()
            os.close(fd)
            os.close(inner)
            rc = p.wait()
        assert time.time() < end, out[-3000:]
        return out, rc


# ---------- 1, 9: /etc/fstab ----------
def test_fstab_lines_that_would_cover_whats_in_use(tmp_path):
    """`tmpfs /tmp` in the old /etc/fstab was mounted over the folder the script works in: no job was found, and it said all was set up."""
    tmp = tmp_path / "t"             # (stands in for /tmp: where the script works)
    tmp.mkdir()
    home = tmp_path / "home"
    old = (f"tmpfs {tmp} tmpfs defaults,noatime 0 0\nnas:/homes {home.parent} nfs defaults 0 0\nnas:/v /var nfs defaults 0 0\n"
           f"nas:/d\t{tmp_path}/My\\040Disk\tnfs\tdefaults,nofail\t0 0\nLABEL=not\\040here /mnt/x ext4 defaults 0 2\nnas:/have /mnt/have nfs ro 0 0\n")
    c = _Computer(tmp_path, {"syncs": [{"id": "a", "source": "/nowhere/a", "dest": "/nowhere/b", "mode": "oneway", "trigger": "cron-user"}]},
                  fstab=old, fstab_now="nas:/have   /mnt/have/ nfs ro 0 0")
    c.kit.write_text(c.kit.read_text().replace("/tmp/bm-restore-", f"{tmp}/bm-restore-"))
    r = c.run("--yes")
    now = c.fstab.read_text()
    assert r.returncode == 0 and "1 job(s) are PAUSED" in r.stdout, r.stdout[-3000:] + r.stderr
    assert f"tmpfs {tmp} tmpfs" in now and "My\\040Disk\tnfs" in now and now.startswith("nas:/have   /mnt/have/ nfs ro 0 0\n")
    assert "nas:/homes" not in now and "/var" not in now and "here" not in now and now.count("nas:/have") == 1, now
    assert [x for x in c.asked().splitlines() if x.startswith("mount ")] == [f"mount {tmp_path}/My Disk"], c.asked()
    assert (tmp_path / "My Disk").is_dir() and not list(tmp_path.glob("My\\*"))
    assert "over your home folder" in r.stdout and "from the next start on" in r.stdout and "aren't connected here" in r.stdout, r.stdout


def test_fstab_stays_when_no_copy_can_be_kept(tmp_path):
    c = _Computer(tmp_path, {}, fstab="nas:/d /mnt/round8-none nfs defaults 0 0\n", fstab_now="# mine\n")
    c.stub("cp", f'case "$*" in *{c.fstab}.before-restore*) exit 1 ;; esac\nexec {shutil.which("cp")} "$@"', log=False)
    r = c.run("--yes")
    assert c.fstab.read_text() == "# mine\n" and "Added." not in r.stdout and "nothing was added" in r.stdout, r.stdout


def test_fstab_labels_with_a_space(tmp_path):
    """LABEL=My\\040Disk was looked up as it's written: never connected."""
    D = _helper(tmp_path, {})
    h = tmp_path / "w/h.py"
    lab = tmp_path / "by-label"
    lab.mkdir()
    (lab / "My\\x20Disk").write_text("")
    h.write_text(h.read_text().replace("/dev/disk/by-", f"{tmp_path}/by-"))
    (tmp_path / "old").write_text("LABEL=My\\040Disk /mnt/r8a ext4 defaults 0 2\nLABEL=Other /mnt/r8b ext4 defaults 0 2\n")
    out = D("fstab", str(tmp_path / "old"), str(tmp_path / "none"), str(tmp_path / "w"), prog="h.py")
    assert [x.split()[0] for x in out] == ["add", "away"], out


def test_a_list_that_cant_be_read_is_not_no_jobs(tmp_path):
    c = _Computer(tmp_path, {"syncs": [{"source": "/a", "dest": "/b", "trigger": "cron-user"}]})       # (no id: the helper stops)
    r = c.run("--yes")
    assert r.returncode == 1 and "No backup or sync jobs" not in r.stdout and "are set up again" not in r.stdout, r.stdout + r.stderr


# ---------- 2: what's there keeps its owner and permissions ----------
def _modes(p):
    return {str(x.relative_to(p)): x.stat().st_mode & 0o777 for x in [p, *p.rglob("*")]}


@pytest.mark.parametrize("tool", ["rsync", "rclone"])
def test_bringing_back_leaves_permissions_alone(tmp_path, tool):
    _needs(tool)
    src, dst = tmp_path / "docs", tmp_path / "stick"
    for d in (src, dst):
        (d / "private").mkdir(parents=True)
        for f in ("a.txt", "private/key"):
            (d / f).write_text(f)
    odd = ["# not a comment", "; nor this", "- x", "line\nbreak", "back\\#101slash", " lead", "dir/"]
    names = [n for n in odd if n != "dir/"]
    for n in names:
        (dst / "private" / n).write_text("odd")
    Path(os.fsdecode(os.fsencode(str(dst)) + b"/caf\xe9")).write_text("latin")
    (dst / "new/deep").mkdir(parents=True)
    (dst / "new/deep/f").write_text("f")
    (dst / "private/key").write_text("a newer key")
    for p in (dst, *dst.rglob("*")):
        p.chmod(0o777)
    os.utime(dst / "private/key", (time.time() + 100,) * 2)
    if tool == "rsync":      # (a copy that does keep permissions: a private folder comes back private)
        (dst / "new/deep").chmod(0o700)
    for p, m in ((src / "a.txt", 0o640), (src / "private/key", 0o600), (src / "private", 0o700), (src, 0o700)):
        p.chmod(m)
    was = _modes(src)
    D = _helper(tmp_path, {"syncs": [{"id": "s", "source": str(src), "dest": str(dst), "mode": "oneway", "trigger": "manual", "tool": tool}]})
    out = D("check", "sync:s")
    assert out[0] == "part" and f"{len(names) + 2} file(s)" in out[1] and "1 file(s) are newer" in out[1], out
    D("bring", "sync:s")
    now = _modes(src)
    assert {k: now[k] for k in was} == was, now
    assert (src / "private/key").read_text() == "a newer key" and all((src / "private" / n).read_text() == "odd" for n in names)
    assert (src / "new/deep/f").read_text() == "f" and os.path.exists(os.fsencode(str(src)) + b"/caf\xe9")
    assert (src / ".backupmanager-kept/replaced-S/private/key").read_text() == "private/key"
    assert D("check", "sync:s")[0] == "ok"
    if tool == "rsync":
        assert now["new/deep"] == 0o700
        shutil.rmtree(src)           # (gone as a whole: it comes back as the copy has it)
        dst.chmod(0o755)
        D("bring", "sync:s") if D("check", "sync:s")[0] == "empty" else pytest.fail("not seen as empty")
        assert src.stat().st_mode & 0o777 == 0o755 and (src / "new/deep/f").is_file()


@pytest.mark.parametrize("tool", ["rsync", "rclone"])
def test_bringing_back_as_root_leaves_the_owner(tmp_path, tool):
    _needs(tool)
    ns = ["unshare", "-r", "--map-auto"]
    # (in a container it can hang for good instead of failing)
    if not shutil.which("unshare") or not shutil.which("timeout") or \
            subprocess.run(["timeout", "-k", "2", "20", *ns, "sh", "-c", 'f=$(mktemp) && chown 5:5 "$f" && chown 0:0 "$f" && rm "$f"'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        # (no pipes: the one that hangs keeps them open, and they were waited for)
        pytest.skip("needs user namespaces with more than one user")
    src, dst = tmp_path / "docs", tmp_path / "stick"
    for d in (src, dst):
        (d / "private").mkdir(parents=True)
        (d / "private/key").write_text("k")
    (dst / "private/lost").write_text("l")
    (dst / "new").mkdir()
    (dst / "new/f").write_text("f")
    (dst / "private/key").write_text("newer")
    os.utime(dst / "private/key", (time.time() + 100,) * 2)
    D = _helper(tmp_path, {"syncs": [{"id": "s", "source": str(src), "dest": str(dst), "mode": "oneway", "trigger": "cron-root", "tool": tool}]})
    go = lambda *a: subprocess.run([*ns, *a], capture_output=True, text=True)        # noqa: E731
    try:
        assert go("chown", "-R", "5:5", str(src)).returncode == 0
        D("check", "sync:s", pre=ns)
        D("bring", "sync:s", pre=ns)
        out = go("find", str(src), "-printf", "%U:%G %P\n").stdout.splitlines()
        assert len(out) >= 7 and any(x.endswith("private/lost") for x in out) and all(x.startswith("5:5 ") for x in out if "kept" not in x), out
        assert any(x.startswith("5:5 ") and x.endswith("replaced-S/private/key") for x in out), out
        assert go("cat", str(src / "private/key")).stdout == "newer"
    finally:
        go("chown", "-R", "0:0", str(src))


# ---------- 3, 7: questions ----------
def test_one_place_looked_at_never_turns_a_mirror_on(tmp_path):
    """One of a mirror's two drives is unplugged: "look in one place only" said whole and turned it on, unasked."""
    _needs("rclone")
    src, one, two = tmp_path / "Work", tmp_path / "drive", tmp_path / "unplugged"
    for d in (src, one):
        d.mkdir()
        (d / "a").write_text("a")
        os.utime(d / "a", (1700000000,) * 2)
    st = {"syncs": [{"id": "work", "source": str(src), "dest": f"{one},{two}", "mode": "oneway", "trigger": "cron-user", "schedule": "0 3 * * *"}]}
    c = _Computer(tmp_path, st, units=["backupmanager-sync-work.timer"])
    out, _ = c.talk(("Number [2]", "5"), ("Number:", "1"), ("Number [2]", ""))
    assert "other places are looked at too" in out and "1 job(s) are PAUSED" in out, out[-3000:]
    assert "enable --now backupmanager-sync-work.timer" not in c.asked()
    (one / "b").write_text("b")          # (the same after bringing files back from that one place)
    (c.home / ".config/backupmanager/state.json").unlink()
    out, _ = c.talk(("Number [1]", "5"), ("Number:", "1"), ("Number [1]", "1"), ("Number [2]", ""))
    assert (src / "b").read_text() == "b" and "1 job(s) are PAUSED" in out and "enable --now backupmanager-sync-work.timer" not in c.asked(), out[-3000:]
    two.mkdir()                          # (the other drive is back: compared, then on)
    shutil.copy2(src / "a", two)
    shutil.copy2(src / "b", two)
    out, _ = c.talk()
    assert "1 of 1 job(s)" in out and "enable --now backupmanager-sync-work.timer" in c.asked(), out[-3000:]


def test_no_terminal_is_no_yes(tmp_path):
    c = _Computer(tmp_path, {}, units=["restic-backup-x.timer"])
    r = c.run()
    assert r.returncode == 1 and "--yes" in r.stderr and not (c.home / ".config").exists() and not c.asked(), r
    assert c.run("--dry-run").returncode == 0
    out, _ = c.talk(("Rebuild this", "\x04"))
    assert "Settings, passwords" not in out and not (c.home / ".config").exists(), out
    out, _ = c.talk(("Rebuild this", ""))         # (an empty line is still the default)
    assert (c.home / ".config/backupmanager/state.json").exists(), out


# ---------- 4: one file as a path ----------
@pytest.mark.parametrize("engine", ["restic", "oldrestic", "borg", "tar"])
def test_a_single_file_is_found_and_comes_back(tmp_path, engine):
    """A plan may name a file (/etc/fstab): no backup "held files of it", so its job stayed paused for ever."""
    tool = engine.replace("old", "")
    _needs(tool)
    src, repo, env = tmp_path / "home/sub", tmp_path / "r", {**os.environ, "HOME": str(tmp_path / "h2"), "RESTIC_PASSWORD": "pw",
                                                            "BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK": "yes"}
    src.mkdir(parents=True)
    f = src / "notes [1].txt"
    f.write_text("notes")
    (src / "beside").write_text("not in the backup")
    run = lambda *a: subprocess.run(a, env=env, check=True, capture_output=True)        # noqa: E731
    if tool == "restic":
        run("restic", "-r", str(repo), "init")
        run("restic", "-r", str(repo), "backup", "--tag", "j", "--host", "pc", str(f))
    elif tool == "borg":
        run("borg", "init", "-e", "none", str(repo))
        run("borg", "create", f"{repo}::j-2026-12-01T01:00:00", str(f))
    else:
        repo.mkdir()
        run("tar", "-czf", str(repo / "j-2026-12-01_01-00-00.tar.gz"), "-C", str(src), f.name)
    (tmp_path / "pw").write_text("pw\n")
    job = {"name": "j", "engine": tool, "repo": str(repo), "sources": [str(f)], "password_file": str(tmp_path / "pw")}
    import socket
    D = _helper(tmp_path, {"restic_jobs" if tool == "restic" else "backup_jobs": [job]}, host=socket.gethostname() if tool == "borg" else "pc")
    key = f"{tool}:j"
    assert D("check", key)[0] == "ok"
    f.write_text("damaged")
    D("whole", key, KIT_OLD_RESTIC="1" if engine == "oldrestic" else "0")
    assert f.read_text() == "notes" and (src / "beside").read_text() == "not in the backup"
    shutil.rmtree(src)
    out = D("check", key)
    assert out[0] == "empty" and "notes [1].txt" in out[1], out
    D("bring", key)
    assert f.is_file() and f.read_text() == "notes" and D("check", key)[0] == "ok"
    # another user name: the same file in that home
    man = tmp_path / "w/x/manifest.json"
    d = json.loads(man.read_text())
    new = tmp_path / "new"
    (new / "sub").mkdir(parents=True)
    job["sources"] = [str(new / "sub" / f.name)]
    st = tmp_path / "w/x/files/0"
    st.write_text(json.dumps({k: [job] for k in json.loads(st.read_text())}))
    man.write_text(json.dumps({**d, "home": str(tmp_path / "home")}))
    assert D("check", key, HOME=str(new))[0] == "empty"
    D("bring", key, HOME=str(new), KIT_OLD_RESTIC="1" if engine == "oldrestic" else "0")
    assert [p.name for p in (new / "sub").iterdir()] == [f.name] and (new / "sub" / f.name).read_text() == "notes"


# ---------- 5: another user name ----------
HOMES = [  # before → after, /home/alex becoming /home/sam
    ("local:/home/alex/r", "local:/home/sam/r"), ("rclone:local:/home/alex/r", "rclone:local:/home/sam/r"), ("notlocal:/home/alex/r", None),
    ("/home/alex/a", "/home/sam/a"), ("/home/alexander/a", None), ('"/home/alex"', '"/home/sam"'), ("cd /home/alex; x", "cd /home/sam; x"),
    ("alex@nas:/home/alex/Copy", None), ('"sftp:alex@nas:/home/alex/r"', None), ("nas:/home/alex/r", None), ("What=nas:/home/alex/r", None),
    ("/mnt/usb/home/alex/x", None), ("/mnt/\u00fc/home/alex/x", None), ("ssh://alex@nas/home/alex/r", None), ("ssh://alex@nas:22/home/alex/r", None),
    ("rest:http://nas:8000/home/alex/", None), ('"$MNT"x ${MNT}/home/alex/x', None),
    ("PATH=$PATH:/home/alex/bin", "PATH=$PATH:/home/sam/bin"), ("/a:/home/alex/b:/c", "/a:/home/sam/b:/c"), ("-v /home/alex/a:/home/alex/b", "-v /home/sam/a:/home/sam/b"),
    ("/mnt/x,alex@nas:/home/alex/C,/home/alex/D", "/mnt/x,alex@nas:/home/alex/C,/home/sam/D"), ("EnvironmentFile=-/home/alex/e", "EnvironmentFile=-/home/sam/e"),
    ("${X:-/home/alex/c}", "${X:-/home/sam/c}"), ("file:///home/alex/c", "file:///home/sam/c"), ('"a\\n/home/alex/c\\n/home/alex\\n"', '"a\\n/home/sam/c\\n/home/sam\\n"'),
    ("A=/home/alex/a\nB='/home/alex/b'", "A=/home/sam/a\nB='/home/sam/b'")]


def test_a_servers_home_folder_stays(tmp_path):
    """Under another user name alex@nas:/home/alex/Copy became alex@nas:/home/sam/Copy: the copy was never found again."""
    (tmp_path / "w/x").mkdir(parents=True)
    kit = {"__name__": "x"}
    src = KIT.split("cat > \"$WORK/h.py\" <<'PY'\n", 1)[1]
    exec("import re\n" + src[src.index("def path_starts"):src.index("def allowed(")], kit)
    for a, b in HOMES:
        for f in (BM.remap_home, lambda d, o, n: kit["remap"](d, o.encode(), n.encode())):
            assert f(a.encode(), "/home/alex", "/home/sam").decode() == (b or a), a
    st = {"syncs": [{"id": "w", "source": "/home/alex-r8/W", "dest": "alex@nas:/home/alex-r8/W", "mode": "copy", "trigger": "manual"}]}
    c = _Computer(tmp_path, st, old_home="/home/alex-r8", files=[("scripts", "~/scripts/x.sh", "D=nas:/home/alex-r8/a\nS=/home/alex-r8/a\n", None)])
    c.run("--yes")
    j = json.loads((c.home / ".config/backupmanager/state.json").read_text())["syncs"][0]
    assert j["source"] == f"{c.home}/W" and j["dest"] == "alex@nas:/home/alex-r8/W"
    assert (c.home / "scripts/x.sh").read_text() == f"D=nas:/home/alex-r8/a\nS={c.home}/a\n"


# ---------- 6: alerts of root's jobs ----------
def test_another_user_number_is_said(tmp_path):
    n = os.getuid() + 1
    c = _Computer(tmp_path, {"backrest_jobs": []}, units=[f"backupmanager-outbox-{n}.path", f"backupmanager-outbox-{n}.timer", "backupmanager-check-x.timer"])
    r = c.run("--yes")
    assert "outbox" not in c.asked() and "enable --now backupmanager-check-x.timer" in c.asked(), c.asked()
    assert "reaches nobody yet" in r.stdout and "Rewrite All Job Files" in r.stdout, r.stdout


# ---------- 8: one folder's trouble ----------
def test_one_folders_error_doesnt_keep_the_others_away(tmp_path):
    _needs("restic")
    a, b = tmp_path / "A", tmp_path / "B"
    for d in (a, b):
        d.mkdir()
        (d / "f").write_text("f")
    env = {**os.environ, "HOME": str(tmp_path / "h2"), "RESTIC_PASSWORD": "pw"}
    for x in (["init"], ["backup", "--tag", "j", "--host", "pc", str(a), str(b)]):
        subprocess.run(["restic", "-r", str(tmp_path / "r"), *x], env=env, check=True, capture_output=True)
    (tmp_path / "pw").write_text("pw\n")
    shutil.rmtree(a)
    shutil.rmtree(b)
    D = _helper(tmp_path, {"restic_jobs": [{"name": "j", "repo": str(tmp_path / "r"), "sources": [str(a), str(b)], "password_file": str(tmp_path / "pw")}]})
    s = tmp_path / "sbin/restic"
    s.write_text(f'#!/bin/bash\n{shutil.which("restic")} "$@" || exit\n[ "$1" = restore ] && {{ echo "Fatal: There were 1 errors" >&2; exit 1; }}\nexit 0\n')
    s.chmod(0o755)
    D("check", "restic:j")
    out = D("bring", "restic:j", ok=False)
    assert (a / "f").is_file() and (b / "f").is_file() and len([x for x in out if "There were 1 errors" in x]) == 2, out


# ---------- 10: passwords while a program installs ----------
def test_the_unpacked_passwords_stay_closed(tmp_path):
    fn = KIT[KIT.index("rclone_now() {"):KIT.index("if rclone_old &&")]
    work, b = tmp_path / "work", tmp_path / "b"
    work.mkdir(mode=0o700)
    b.mkdir()
    (b / "curl").write_text('''#!/bin/bash
o=; while [ $# -gt 0 ]; do [ "$1" = -o ] && o=$2; u=$1; shift; done
case "$u" in *version.txt) echo "rclone v9.9.9" ;; *SHA256SUMS) for m in amd64 arm64 arm-v7; do printf '%s  rclone-v9.9.9-linux-%s.deb\\n' "$(printf pkg | sha256sum | cut -d' ' -f1)" "$m"; done > "$o" ;; *) printf pkg > "$o" ;; esac
''')
    (b / "apt-get").write_text(f'#!/bin/bash\nstat -c %a {work} "$(dirname "$3")" "$3" > {tmp_path}/saw\nprintf "%s" "$3" > {tmp_path}/where\n')
    for f in b.iterdir():
        f.chmod(0o755)
    if os.uname().machine not in ("x86_64", "aarch64", "armv7l"):
        pytest.skip("no package for this kind of computer")
    r = subprocess.run(["bash", "-c", f'WORK={work}; PM=apt-get; asroot() {{ "$@"; }}; need() {{ :; }}; warn() {{ echo "$*"; }}\n{fn}rclone_now; echo rc=$?'],
                       env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"}, capture_output=True, text=True, umask=0o022)
    assert "rc=0" in r.stdout and (tmp_path / "saw").read_text().split() == ["700", "755", "644"], r
    where = Path((tmp_path / "where").read_text())
    assert not str(where).startswith(str(work)) and not where.parent.exists()


def test_the_decrypted_archive_is_yours_alone(tmp_path):
    c = _Computer(tmp_path, {})
    plain = tmp_path / "plain.tgz"
    c.archive.rename(plain)
    c.archive.write_text("encrypted, let's say")
    c.stub("gpg", f'while [ $# -gt 0 ]; do [ "$1" = -o ] && o=$2; shift; done\ncat {plain} > "$o"; stat -c %a "$o" > {tmp_path}/mode', log=False)
    out, _ = c.talk(("Rebuild this", "n"))
    assert (tmp_path / "mode").read_text() == "600\n", out


# ---------- 11 ----------
def test_help_says_which_copy_is_used(tmp_path):
    (tmp_path / "k.sh").write_text(KIT)
    out = subprocess.run(["bash", str(tmp_path / "k.sh"), "--help"], capture_output=True, text=True).stdout
    assert "every place that's connected is looked at" in out and "preferred" not in out and out.rstrip().endswith("====")
