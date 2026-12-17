"""Round 8 (2026-12-16): virtual machines, the first-backup guide and the recovery rehearsal. Each test runs the thing."""
import json
import os
import shutil
import subprocess
import types
from pathlib import Path

import pytest
from conftest import load_bm, write_state

BM = load_bm()
GB = 1024 ** 3


def needs(*tools):
    for t in tools:
        if not shutil.which(t):
            pytest.skip(f"{t} isn't installed here")


def fake(folder: Path, name: str, body: str) -> None:
    folder.mkdir(exist_ok=True)
    (folder / name).write_text("#!/bin/bash\n" + body)
    (folder / name).chmod(0o755)


def inside(tmp_path, plan=None, **names):
    """The rehearsal's own script for the VM, with its /dr in a throw-away folder."""
    dr = tmp_path / "dr"
    dr.mkdir(exist_ok=True)
    m = types.ModuleType("drin")
    exec(compile(BM.DR_INSIDE_PY, "dr-inside.py", "exec"), m.__dict__)
    m.DR, m.PLAN = str(dr), plan or {}
    m.SCRATCH_RESULT = str(dr / "restore-result.json")
    for k, v in names.items():
        setattr(m, k, v)
    return m


def step(vm):
    return {"type": "vm", "vm": vm, "mode": "snapshot", "folder": "/defs"}


def vm_of(name, path, **kw):
    return {"name": name, "state": "shut off", "uri": "qemu:///system",
            "disks": [{"path": str(path), "type": "file", "target": "vda", "size": 1, "readable": True, "backing": [], **kw}]}


# ---------- virtual machines
async def open_protect(bm, app, pilot, r, job):
    """🛡 Back it up with this job: the editor that opens."""
    await pilot.pause()
    for _ in range(10):
        if len(app.screen_stack) > 1:
            app.pop_screen()
            await pilot.pause()
    got = {}
    app.push_screen = lambda scr, cb=None: got.setdefault("asked", []).append((scr, cb))
    app._vm_protect(r)
    form, go = got["asked"].pop(0)
    go({"job": job, "mode": "snapshot", "folder": str(bm.HOME / "vm-definitions")})
    return form, got["asked"]


async def test_a_second_vm_on_the_guides_job_is_really_backed_up(bm, tmp_path):
    imgs = tmp_path / "images"
    imgs.mkdir()
    for n in "ab":
        (imgs / f"{n}.qcow2").write_text("x")
    p, _why = bm.fb_kind_preset("vm", vm_of("a", imgs / "a.qcow2"))
    b = str(imgs / "b.qcow2")
    assert b in p["excludes"]
    job = {"name": "vm-a", "repo": "/r", "source": p["sources"][0], "sources": p["sources"], "password_file": "/x",
           "excludes": bm.excl_text(p["excludes"]), "pre_steps": p["pre_steps"]}
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        app.state["restic_jobs"] = [job]
        _form, asked = await open_protect(bm, app, pilot, vm_of("b", b), "restic:vm-a")
        pf = asked[0][0].prefill
        assert b not in bm.excl_list(pf["excludes"]) and "*.bm-backup" in bm.excl_list(pf["excludes"])
        assert b in asked[0][0].notice
        saved = {**job, **pf}
    half = {"restic_jobs": [{**job, "pre_steps": job["pre_steps"] + [step("b")]}]}       # (as an older version saved it)
    mark, why, _ = bm.vm_status(half, vm_of("b", b))
    assert mark == "⚠️" and b in why
    assert bm.vm_status({"restic_jobs": [saved]}, vm_of("b", b))[0] == "✅"
    assert bm.vm_status({"restic_jobs": [saved]}, vm_of("a", imgs / "a.qcow2"))[0] == "✅"


@pytest.mark.parametrize("pat,out", [("*.qcow2", True), ("/v/images", True), ("images/", True), ("/v/*/b.qcow2", True), ("/v/**/b*", True),
                                     ("b.qcow", False), ("/images", False), ("*.raw", False), ("/v/images/a.qcow2", False),
                                     ("[ab].qcow2", True), ("[^b].qcow2", None), ("[!b].qcow2", None), ("/v/images/b\\.qcow2", True), ("mages", False)])
def test_excludes_are_read_as_the_tool_reads_them(tmp_path, pat, out):
    f = "/v/images/b.qcow2"
    if out is None:              # ("not these" is written ^ for restic, ! for Borg)
        assert bool(BM.job_leaves_out("borg", {"sources": ["/v"], "excludes": ["[!b].qcow2"]}, f)) is False
        out = bool(BM.job_leaves_out("restic", {"sources": ["/v"], "excludes": [pat]}, f))
        assert out is (pat == "[!b].qcow2")
    for kind in ("restic", "borg", "tar") if "[!" not in pat and "[^" not in pat else ():
        assert bool(BM.job_leaves_out(kind, {"sources": ["/v"], "excludes": pat + "\n"}, f)) is out, (kind, pat)
    # and restic itself agrees
    if shutil.which("restic"):
        root = tmp_path / "v" / "images"
        root.mkdir(parents=True)
        (root / "b.qcow2").write_text("x")
        real = str(tmp_path) + pat if pat.startswith("/") else pat
        env = {**os.environ, "RESTIC_PASSWORD": "x", "RESTIC_REPOSITORY": str(tmp_path / "r")}
        subprocess.run(["restic", "init", "-q"], env=env, check=True, capture_output=True)
        subprocess.run(["restic", "backup", "-q", "--exclude", real, str(tmp_path / "v")], env=env, check=True, capture_output=True)
        ls = subprocess.run(["restic", "ls", "latest"], env=env, check=True, capture_output=True, text=True).stdout
        assert ("b.qcow2" not in ls) is out


def test_excludes_of_kopia_and_a_backrest_plan():
    f = "/v/images/b.qcow2"
    k = lambda ex: bool(BM.job_leaves_out("kopia", {"sources": ["/v"], "excludes": ex + "\n"}, f))  # noqa: E731
    assert k("/v/images/b.qcow2") and k("*.qcow2") and k("/images") and not k("v") and not k("/v/images/a.qcow2")
    plan = {"name": "p", "paths": ["/userdata"], "maps": [{"snap": "/userdata", "host": "/v"}], "excludes": ["/userdata/images/b.qcow2"]}
    assert BM.job_leaves_out("backrest", plan, f) and not BM.job_leaves_out("backrest", plan, "/v/images/a.qcow2")
    plan = {"name": "p", "paths": ["/v"], "iexcludes": ["*.QCOW2"]}          # (an old plan: no mappings saved)
    assert BM.job_leaves_out("backrest", plan, f)
    assert not BM.job_leaves_out("restic", {"sources": ["/v"], "excludes": ["*.qcow2", "!b.qcow2"]}, f)
    assert not BM.job_leaves_out("restic", {"source": "/v"}, f)


def test_a_disk_that_is_no_file_is_named(monkeypatch, tmp_path):
    f = tmp_path / "web.qcow2"
    f.write_text("x")

    def virsh(cmd, **_k):
        if "list" in cmd:
            return 0, "web\n"
        if "domstate" in cmd:
            return 0, "running\n"
        if "domblklist" in cmd:
            return 0, (" Type Device Target Source\n-----\n" f" file disk vda {f}\n volume disk vdb data pool.img\n"
                       " network disk vdc rbd/x\n file cdrom sda -\n")
        return 1, ""
    monkeypatch.setattr(BM, "_run_quiet", virsh)
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n)
    (vm,) = BM.vm_inventory()
    assert [d["path"] for d in vm["disks"]] == [str(f)]             # (code that reads them as files isn't disturbed)
    st = {"restic_jobs": [{"name": "j", "sources": [str(tmp_path)], "repo": "/r", "pre_steps": [step("web")]}]}
    mark, why, _ = BM.vm_status(st, vm)
    assert mark == "⚠️" and "data pool.img" in why and "rbd/x" in why
    assert BM.vm_unprotected(st)
    p, _ = BM.fb_kind_preset("vm", vm)
    assert "data pool.img" in p["note"] and "⚠️" in p["note"]
    s = BM.vm_restore_script("web", [str(f)], "/d/web.xml", "/r", unseen=BM.vm_unseen_text(vm))
    assert "data pool.img" in s and subprocess.run(["bash", "-n"], input=s, text=True, capture_output=True).stderr == ""


def run_vm_restore(tmp_path, sudo, bases=None, closed=None):
    """The generated restore script, run; sudo is a stand-in."""
    b, live, r = tmp_path / "bin", tmp_path / "live", tmp_path / "r"
    fake(b, "sudo", sudo)
    fake(b, "virsh", 'case "$*" in *list*) echo web;; *domstate*) echo "shut off";; esac; exit 0\n')
    live.mkdir(exist_ok=True)
    (live / "web.qcow2").write_text("CURRENT")
    for f in [live / "web.qcow2", tmp_path / "web.xml", *(bases or [])]:
        to = Path(str(r) + str(f))
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_text("RESTORED")
    s = BM.vm_restore_script("web", [str(live / "web.qcow2")], str(tmp_path / "web.xml"), str(r), bases=[str(x) for x in bases or []])
    if closed:
        closed.chmod(0)
    p = subprocess.run(["bash", "-c", s], input="y\n" * 9, text=True, capture_output=True, timeout=60,
                       env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"})
    return p, live


@pytest.mark.skipif(os.geteuid() == 0, reason="root can enter every folder")
def test_vm_restore_keeps_a_disk_you_cannot_see(tmp_path):
    live = tmp_path / "live"
    live.mkdir()
    base = live / "base.img"
    base.write_text("SHARED BASE")
    # ("root" may look into the folder; you may not — it's closed again after each command)
    try:
        p, _l = run_vm_restore(tmp_path, f'[ "$1" = -v ] && {{ chmod 000 {live}; exit 0; }}\nchmod 755 {live}; "$@"; rc=$?; chmod 000 {live}; exit $rc\n',
                               [base], closed=live)
    finally:
        live.chmod(0o755)
    kept = list(live.glob("web.qcow2.before-restore-*"))
    assert p.returncode == 0, (p.stdout, p.stderr)
    assert len(kept) == 1 and kept[0].read_text() == "CURRENT" and (live / "web.qcow2").read_text() == "RESTORED"
    assert base.read_text() == "SHARED BASE"


def test_vm_restore_stops_when_sudo_does(tmp_path):
    p, live = run_vm_restore(tmp_path, "exit 1\n")
    assert p.returncode == 1 and "nothing was changed" in p.stdout
    shutil.rmtree(live)
    # sudo that stops working half-way: "can't look" isn't "isn't there"
    p, live = run_vm_restore(tmp_path, 'case "$1 $2 $3" in "test -e"*|"test ! -e"*) exit 1;; "-v "*) exit 0;; esac\nexec "$@"\n')
    assert p.returncode == 1 and "Could not look at" in p.stdout and (live / "web.qcow2").read_text() == "CURRENT"


def test_vm_restore_odd_names_and_a_half_copied_base(tmp_path):
    base = tmp_path / "bases" / "base.img"
    half = f'[ "$1" = cp ] && [[ "$*" == *base.img* ]] && {{ echo half > "${{@: -1}}"; exit 1; }}\n[ "$1" = -v ] && exit 0\nexec "$@"\n'
    p, _live = run_vm_restore(tmp_path, half, [base])
    assert p.returncode != 0 and not base.exists(), "a half copy isn't taken for the base image"
    p, _live = run_vm_restore(tmp_path, '[ "$1" = -v ] && exit 0\nexec "$@"\n', [base])
    assert p.returncode == 0 and base.read_text() == "RESTORED"
    s = BM.vm_restore_script("w", ["/v/$(touch pwned).qcow2"], "/d/w.xml", "/r")
    fake(tmp_path / "bin", "sudo", '[ "$1" = -v ]\n')
    p = subprocess.run(["bash", "-c", s], cwd=tmp_path, capture_output=True, text=True, env={**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"})
    assert "Missing: /r/v/$(touch pwned).qcow2" in p.stdout and not (tmp_path / "pwned").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can list every folder")
def test_a_folder_you_may_only_pass_through(tmp_path, monkeypatch):
    imgs = tmp_path / "images"
    imgs.mkdir()
    f = imgs / "web.qcow2"
    f.write_text("x")
    imgs.chmod(0o311)
    try:
        assert os.access(f, os.R_OK) and not BM.vm_can_read(str(f))
        p, why = BM.fb_kind_preset("vm", vm_of("web", f))
        assert p is None and "Only root" in why
        job = {"name": "j", "sources": [str(imgs)], "repo": "/r", "pre_steps": [step("web")]}
        vm = vm_of("web", f, readable=BM.vm_can_read(str(f)))
        assert BM.vm_status({"restic_jobs": [job]}, vm)[0] == "⚠️"
        assert BM.vm_status({"restic_jobs": [{**job, "sources": [str(f)]}]}, vm)[0] == "✅"      # (named itself: no list needed)
    finally:
        imgs.chmod(0o755)
    assert BM.vm_can_read(str(f))


async def test_protect_adds_the_base_image_and_offers_to_read_it(bm, tmp_path, monkeypatch):
    imgs, bases = tmp_path / "images", tmp_path / "bases"
    for d in (imgs, bases):
        d.mkdir()
    (imgs / "web.qcow2").write_text("x")
    (bases / "cloud.img").write_text("x")
    r = vm_of("web", imgs / "web.qcow2", backing=[str(bases / "cloud.img")])
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        _f, asked = await open_protect(bm, app, pilot, r, "new:restic")
        assert str(bases) in asked[0][0].prefill["sources"] and str(imgs) in asked[0][0].prefill["sources"]
        monkeypatch.setattr(bm, "vm_can_read", lambda p: "bases" not in str(p))
        _f, asked = await open_protect(bm, app, pilot, r, "new:restic")
        ran = []
        app._run_terminal_steps = lambda steps, intro="": ran.extend(steps) or True
        monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n)
        assert isinstance(asked[0][0], bm.ActionMenuModal)
        asked[0][1]("yes")
        assert any(c[-1] == str(bases) for c in ran) and any(c[-1] == str(bases / "cloud.img") for c in ran)


# ---------- the guide's password
def test_a_password_with_a_space_at_its_end(tmp_path):
    assert BM.typed_password_problem("correct horse battery") is None and BM.typed_password_problem("") is None
    for pw in (" correct horse", "correct horse ", "correct horse\t"):
        assert BM.typed_password_problem(pw) and "password file" in BM.typed_password_problem(pw, True)
    needs("restic")
    (tmp_path / "pw").write_text("correct horse \n")
    env = {**os.environ, "RESTIC_REPOSITORY": str(tmp_path / "r")}
    subprocess.run(["restic", "init", "-q", "--password-file", tmp_path / "pw"], env=env, check=True, capture_output=True)
    opens = lambda pw: subprocess.run(["restic", "cat", "config"], env={**env, "RESTIC_PASSWORD": pw}, capture_output=True).returncode == 0  # noqa: E731
    assert opens("correct horse") and not opens("correct horse "), "why it's refused"


async def test_guide_and_editors_refuse_it(bm):
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        got = {}
        app._fb = {"engine": "restic", "dest": {"kind": "drive"}}
        app._fb_form = lambda *a, **k: got.update(k)
        app._fb_password()
        ask = lambda pw, how="own": got["validate"]({"how": how, "pw1": pw, "pw2": pw})  # noqa: E731
        assert ask("twelve characters ") and not ask("twelve characters") and not ask(" ", "make")
        app.push_screen = lambda scr, cb=None: got.update(form=scr)
        app._open_backup_job_modal("borg")
        v = {"name": "x", "repo": "/r", "source": [str(bm.HOME)], "rawpass": "twelve characters ", "keep_daily": "7"}
        check = got["form"].validate_fn if hasattr(got["form"], "validate_fn") else next(
            x for x in vars(got["form"]).values() if callable(x) and getattr(x, "__name__", "") == "validate")
        assert "space" in (check(v) or "") and not check({**v, "import": True}) and not check({**v, "rawpass": "twelve", "rawpass2": "twelve"})


# ---------- the rehearsal, on this computer
@pytest.fixture()
def stage(tmp_path, monkeypatch):
    """dr_stage on a real restic repository, with its staging folder in tmp_path."""
    needs("restic")
    src = tmp_path / "src"
    for d in ("Photos [2020]", "st*r", "plain", "odd $HOME "):
        (src / d).mkdir(parents=True)
        (src / d / "f").write_text(d)
    (src / "loose[1].txt").write_text("x")
    (tmp_path / "pw").write_text("x\n")
    env = {**os.environ, "RESTIC_PASSWORD": "x", "RESTIC_REPOSITORY": str(tmp_path / "repo")}
    subprocess.run(["restic", "init", "-q"], env=env, check=True, capture_output=True)
    write_state(BM)
    folder = tmp_path / "plan"
    folder.mkdir()

    def run(items, mode="light", stacks=(), **kw):
        out = subprocess.run(["restic", "backup", "--json", "-q", str(src)], env=env, check=True, capture_output=True, text=True).stdout
        sid = json.loads(out.splitlines()[-1])["snapshot_id"]
        monkeypatch.setattr(BM, "dr_ctx", lambda _s, _src: {
            "kind": "restic", "repo": str(tmp_path / "repo"), "pass_file": str(tmp_path / "pw"), "sudo": False, "env": {}, "flags": [],
            "filter": [], "maps": [], "name": "j", "label": "j"})
        plan = {"name": "x", "mode": mode, "stage": str(tmp_path / "stage"), "items": [{"src": 0, "size": 1, **i} for i in items],
                "sources": [{"label": "docs", "snap_id": sid, "short_id": sid[:8], "time": ""}], "stacks": list(stacks), **kw}
        (folder / "plan.json").write_text(json.dumps(plan))
        shutil.rmtree(tmp_path / "stage" / "tree", ignore_errors=True)
        rc = BM.dr_stage(folder)
        return rc, json.loads((folder / "stage-notes.json").read_text()), Path(str(tmp_path / "stage" / "tree") + str(src))
    return src, run, folder


def test_names_with_brackets_come_back_in_a_rehearsal(stage):
    src, run, _f = stage
    items = [{"path": str(src / d), "action": "restore"} for d in ("Photos [2020]", "st*r", "odd $HOME ")] + \
        [{"path": str(src), "action": "restore", "files_only": [str(src / "loose[1].txt")]}]
    rc, notes, tree = run(items)
    assert rc == 0 and notes == [] and (tree / "Photos [2020]" / "f").exists() and (tree / "loose[1].txt").exists()
    assert (tree / "odd $HOME " / "f").exists()


def test_what_did_not_come_back_is_said(stage):
    src, run, _f = stage
    _rc, notes, tree = run([{"path": str(src / "plain"), "action": "restore"}, {"path": str(src / "gone"), "action": "restore"}])
    assert (tree / "plain" / "f").exists() and len(notes) == 1 and notes[0].startswith("⚠️") and "gone" in notes[0]
    _rc, notes, _t = run([{"path": str(src / "plain"), "action": "restore", "more": 500}])
    assert "500 more files" in notes[0]


def test_a_line_of_an_include_file():
    for f in (BM.restic_include_line, inside_names()["literal_line"]):
        assert f("/a/[x] $HOME") == "/a/\\[x\\] $$HOME" and f("/a/end ") == "/a/end[ ]" and f("/a/b") == "/a/b"


def inside_names():
    ns: dict = {"__name__": "drin"}
    exec(compile(BM.DR_INSIDE_PY, "dr-inside.py", "exec"), ns)
    return ns


def test_compose_files_a_stack_needs_go_along(stage, tmp_path, monkeypatch):
    src, run, folder = stage
    app = src / "app"
    (app / "more").mkdir(parents=True)
    (app / "compose.yml").write_text("include:\n  - more/extra.yml\nservices:\n  web:\n    image: web\n    env_file: app.env   # its own\n"
                                     "  db:\n    extends:\n      file: base.yaml\n      service: db\n    env_file:\n      - path: ./db.env\n"
                                     "        required: false\n      - \"two words.env\"\n    volumes:\n      - ./secret.txt:/x\n")
    (app / "more" / "extra.yml").write_text("services:\n  x:\n    image: x\n    env_file: [x.env, missing.env]\n")
    for f in ("app.env", "db.env", "two words.env", "base.yaml", "secret.txt", "more/x.env", ".env"):
        (app / f).write_text("A=1\n")
    want = {"compose.yml", ".env", "app.env", "db.env", "two words.env", "base.yaml", "more/extra.yml", "more/x.env"}
    st = {"name": "app", "dir": str(app), "file": str(app / "compose.yml"), "start": True}
    _rc, _n, _t = run([{"path": str(app), "action": "scratch"}], "scratch", [st])
    hint = Path(str(tmp_path / "stage" / "hint") + str(app))
    assert {str(p.relative_to(hint)) for p in hint.rglob("*") if p.is_file()} == want
    (tmp_path / "stage" / "full").mkdir()
    monkeypatch.setattr(BM.os.path, "ismount", lambda p: True)
    _rc, _n, _t = run([{"path": str(app), "action": "restore"}], "full", [st])
    mins = (tmp_path / "stage" / "full" / "min-files.txt").read_text().split("\n")
    assert {os.path.relpath("/" + m, app) for m in mins if m} == want


def test_images_that_cannot_be_named_are_said(tmp_path, capsys):
    f = tmp_path / "compose.yml"
    f.write_text("x")
    m = inside(tmp_path, {"stacks": [{"name": "my app", "dir": str(tmp_path), "file": str(f)}]}, stack_config=lambda st: (None, "no env file"))
    m.cmd_images()
    line = capsys.readouterr().out.strip()
    sh = BM.dr_files({"name": "x", "stage": "/var/tmp/bmdr-x", "items": [], "sources": [], "stacks": []}, "python3", "/bm")["rehearse.sh"]
    fn = sh[sh.index("images() {"):sh.index("gateway_start() {")]
    subprocess.run(["bash", "-c", f"vm() {{ echo '{line}'; }}; IP_BUILD=1; SCRATCH=0\n{fn}\nimages"], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "plan.json").write_text(json.dumps({"name": "x", "sources": [], "items": [{"action": "restore", "size": 1}], "stacks": []}))
    (tmp_path / "report.json").write_text(json.dumps({"isolation": {"ok": True}}))
    text, ok = BM.dr_report_text(tmp_path)
    assert not ok and "my_app" in text and "can't read its files" in text


def test_a_folder_with_thousands_of_files():
    entries = [(f"/d/f{i}", "file", 10) for i in range(2500)] + [("/d/app/compose.yml", "file", 1), ("/d/big/x", "file", 5000)]
    it = next(x for x in BM.dr_plan_items(entries, ["/d"], set(), 100, {"/d/app"}) if x["path"] == "/d")
    assert len(it["files_only"]) == 2000 and it["more"] == 500 and it["size"] == 20000 and "2500" in it["why"]
    it = next(x for x in BM.dr_plan_items(entries, ["/d"], set(), 100, {"/d/app"}, 20000) if x["path"] == "/d")
    assert len(it["files_only"]) == 2500 and "more" not in it and "why" not in it


@pytest.mark.parametrize("kind,tool", [("borg", "borg"), ("kopia", "kopia")])
def test_a_compose_file_in_another_encoding(tmp_path, monkeypatch, kind, tool):
    fake(tmp_path / "bin", tool, "printf 'image: x # caf\\xe9\\n'\n")
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    got = BM.dr_read({"kind": kind, "envd": {}, "repo": "/r"}, {"id": "a", "root": "k1", "paths": ["/d"]}, "/d/compose.yml")
    assert got and got.startswith("image: x")


# ---------- the rehearsal, inside the VM
def test_restored_files_are_moved_not_copied(tmp_path):
    srv = tmp_path / "srv"
    m = inside(tmp_path, SAFE_TOP=(str(srv),))
    (srv / "app").mkdir(parents=True)
    (srv / "app" / "mine").write_text("here already")
    src = Path(m.DR + "/restore" + str(srv))
    (src / "app" / "sub").mkdir(parents=True)
    (src / "new").mkdir()
    (src / "app" / "sub" / "f").write_text("f")
    (src / "new" / "big").write_text("b")
    (src / "new").chmod(0o750)
    ino = os.stat(src / "new" / "big").st_ino
    assert m.cmd_place() == 0
    assert os.stat(srv / "new" / "big").st_ino == ino, "moved: the disk never holds it twice"
    assert (srv / "app" / "mine").exists() and (srv / "app" / "sub" / "f").read_text() == "f"
    assert (srv / "new").stat().st_mode & 0o777 == 0o750
    assert not any(p.is_file() for p in Path(m.DR + "/restore").rglob("*"))
    assert json.loads(Path(m.DR, "placed.json").read_text())["failed"] == []


def test_what_could_not_be_placed_is_in_the_report(tmp_path):
    needs("rsync")
    srv = tmp_path / "srv"
    m = inside(tmp_path, {"mode": "light"}, SAFE_TOP=(str(srv),), isolate=lambda: True, mount_shares=lambda: None, disable_restored=lambda: None)
    src = Path(m.DR + "/restore" + str(srv))
    src.mkdir(parents=True)
    (src / "x").write_text("x")
    (srv / "x").mkdir(parents=True)                # (a folder is in the way)
    m.cmd_place()
    assert json.loads(Path(m.DR, "placed.json").read_text())["failed"]
    m.cmd_run()
    notes = json.loads(Path(m.DR, "report.json").read_text())["notes"]
    assert any("couldn't put" in n for n in notes) and (src / "x").exists()


def test_dr_restore_says_what_did_not_come_back(tmp_path, monkeypatch):
    data = tmp_path / "home" / "d"
    plan = {"sources": [{"label": "docs", "snap_id": "abc"}], "items": [
        {"src": 0, "action": "scratch", "path": p, "target": str(data) + p} for p in ("/a [1]", "/b")]}
    m = inside(tmp_path, plan, SAFE_TOP=(str(data),), run_env=lambda *a: (0, "", ""))
    log = tmp_path / "args"
    fake(tmp_path / "bin", "restic", f'[ "$1" = version ] && {{ echo "restic 0.16.4"; exit 0; }}\nprintf "%s\\n" "$@" > {log}\n'
                                     f'mkdir -p "{m.DR}/scratch/0/a [1]"; echo x > "{m.DR}/scratch/0/a [1]/f"; [ -f {tmp_path}/b ] && mkdir "{m.DR}/scratch/0/b"; exit 0\n')
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    monkeypatch.setattr(m.getpass, "getpass", lambda *_a: "x")
    res = lambda: json.loads(Path(m.SCRATCH_RESULT).read_text())["0"]  # noqa: E731
    m.cmd_restore()
    assert "/a \\[1\\]" in log.read_text().split("\n")
    assert res()["ok"] is False and "/b" in res()["problem"] and (data / "a [1]" / "f").exists()
    (tmp_path / "b").write_text("")
    m.move_in, real = lambda *a: ["no space left"], m.move_in
    m.cmd_restore()
    assert res()["ok"] is False and "no space" in res()["problem"] and Path(m.DR, "scratch/0/b").exists(), "kept"
    m.move_in = real
    m.cmd_restore()
    assert res()["ok"] is True and not Path(m.DR, "scratch/0").exists()


def test_a_mounted_database_folder_starts_empty(tmp_path):
    """Run in a private mount namespace: the database folder is a mount, as in a Full rehearsal."""
    needs("unshare", "mount", "python3")
    (tmp_path / "dr").mkdir()
    (tmp_path / "in.py").write_text(BM.DR_INSIDE_PY)
    (tmp_path / "t.py").write_text(f"""import os, sys
sys.path.insert(0, {str(tmp_path)!r})
import importlib; m = importlib.import_module("in"); m.DR = {str(tmp_path / 'dr')!r}
db = {str(tmp_path / 'db')!r}; os.makedirs(db); open(db + "/old", "w").close()
svc = {{"volumes": [{{"type": "bind", "source": db, "target": "/var/lib/postgresql/data"}}]}}
if sys.argv[1] == "mounted":
    data = {str(tmp_path / 'data')!r}; os.makedirs(data); open(data + "/PG_VERSION", "w").close(); os.chmod(data, 0o700)
    if m.run(["mount", "--bind", data, db])[0]: sys.exit(77)
for _ in (1, 2):      # (checked a second time, too)
    notes = []
    m.fresh_data(svc, notes)
    assert os.listdir(db) == [] and notes, (os.listdir(db), notes)
    open(db + "/new", "w").close()
if sys.argv[1] == "mounted":
    assert os.listdir(data) == ["PG_VERSION"] and os.stat(db).st_mode & 0o777 == 0o700
""")
    for how in ("plain", "mounted"):
        shutil.rmtree(tmp_path / "db", ignore_errors=True)
        r = subprocess.run(["unshare", "-rm", "python3", str(tmp_path / "t.py"), how], capture_output=True, text=True, timeout=60)
        if r.returncode == 77 or "unshare" in r.stderr:
            pytest.skip("no private mounts here: " + r.stderr[-200:])
        assert r.returncode == 0, r.stderr


def test_an_empty_database_is_not_loaded(tmp_path, monkeypatch):
    needs("gzip")
    fake(tmp_path / "bin", "docker", 'case "$*" in *"select datname"*) printf "postgres\\nmy app\\n";; *"count("*) '
                                     'case "$*" in *"-d postgres"*) echo ${IN_PG:-0};; *) echo ${IN_APP:-0};; esac;; '
                                     '*) cat >/dev/null; echo "ERROR:  no such extension" >&2;; esac\n')
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    m = inside(tmp_path)
    (tmp_path / "db.sql").write_text("x")
    load = lambda: m.load_checked("c", "postgres", "u", str(tmp_path / "db.sql"))  # noqa: E731
    assert load()["loaded"] is False and "isn't one table" in load()["detail"]
    monkeypatch.setenv("IN_PG", "3")                # (some apps keep theirs in the database called "postgres")
    assert load()["loaded"] is True
    monkeypatch.setenv("IN_PG", "0")
    monkeypatch.setenv("IN_APP", "7")
    assert load()["loaded"] is True and m.db_tables("c", "postgres", "u") is not None
    m.db_tables = lambda *a, **k: None              # (couldn't be asked: no verdict of its own)
    assert load()["loaded"] is True


def test_a_container_that_did_its_one_job(tmp_path):
    rows = [{"Name": "a-web-1", "Service": "web", "State": "running"}, {"Name": "a-init-1", "Service": "init", "State": "exited", "ExitCode": 0}]
    m = inside(tmp_path, compose_ps=lambda st: rows, run=lambda *a, **k: (0, "", ""))

    def ok(cfg, over=None):
        rows[1].update({"ExitCode": 0, **(over or {})})
        res = {"ports": [], "dbs": [], "notes": []}
        m.summarize({}, res, {"services": {"web": {}, "init": cfg}})
        return res["ok"]
    assert ok({}) and ok({"restart": "on-failure"})
    assert not ok({"restart": "unless-stopped"}) and not ok({}, {"ExitCode": 1})
    rows[0]["State"], rows[0]["ExitCode"] = "exited", 0
    assert not ok({}), "nothing runs"


# ---------- the rehearsal page
async def test_planned_again_it_stays_monthly(bm, tmp_path, monkeypatch):
    timers = []
    monkeypatch.setattr(bm, "install_dr_timer", lambda r, on: timers.append(on) or (True, ""))
    d = tmp_path / "reh"
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        got = {}
        app.push_screen = lambda scr, cb=None: got.update(cb=cb)
        app._menu_fns = lambda title, *a, **k: got.update(title=title)

        def plan(mode):
            app.state["rehearsals"] = [{"name": "x", "dir": str(d), "monthly": True, "last_run": 1, "last_ok": True}]
            app._dr_review({"dir": str(d)}, {"name": "x", "mode": mode, "stage": "/var/tmp/bmdr-x", "items": [], "stacks": [], "syncs": [],
                                             "host_files": [], "ram": 2048, "store": str(tmp_path), "store_kind": "dir", "immich_ml": False,
                                             "sources": [{"label": "j", "kind": "restic"}]}, [])
            monkeypatch.setattr(bm, "dr_space", lambda p: (0, None, 0, None))
            app._confirm = lambda t, b, l, fn, *a, **k: fn()
            got["cb"]({"x": 1})
            (rec,) = app.state["rehearsals"]
            return rec
        rec = plan("light")
        assert rec["monthly"] is True and "last_ok" not in rec and timers == [] and "every month" in got["title"]
        rec = plan("scratch")
        assert not rec.get("monthly") and timers == [False] and "turned off" in got["title"]


async def test_remove_a_rehearsal_whose_folder_is_gone(bm, tmp_path, monkeypatch):
    timers = []
    monkeypatch.setattr(bm, "install_dr_timer", lambda r, on: timers.append(on) or (True, ""))
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        said = []
        app._confirm = lambda t, b, l, fn, *a, **k: (said.append(b), fn())
        app._result = lambda t, ok, b: said.append(b)

        def remove(r):
            app.state["rehearsals"] = app.dr_items = [r]
            app._table_row = lambda *_a: r
            next(fn for label, fn in app._dr_row_menu() if label.startswith("🗑"))()
        left = tmp_path / "left"
        left.mkdir()
        (left / "notes.txt").write_text("mine")
        remove({"name": "My PC", "dir": str(left), "monthly": True})
        assert app.state["rehearsals"] == [] and timers == [False] and (left / "notes.txt").exists()
        assert any("bmdr-my-pc" in s and "/var/tmp/bmdr-my-pc" in s for s in said)
        # one that can't be ended now: it stays listed, and no longer says "monthly" — its timer is gone
        (left / "rehearse.sh").write_text("exit 1\n")
        app._run_terminal_steps = lambda *a, **k: False
        remove({"name": "My PC", "dir": str(left), "monthly": True})
        assert len(app.state["rehearsals"]) == 1 and not app.state["rehearsals"][0].get("monthly") and timers == [False, False]


# ---------- found when these fixes were checked
def test_a_folder_inside_another_is_planned_once(stage):
    src, run, _f = stage
    entries = [(str(src), "dir", 0), (str(src / "plain"), "dir", 0), (str(src / "plain" / "f"), "file", 5)]
    items = BM.dr_plan_items(entries, [str(src), str(src / "plain") + "/", str(src)], set(), 1 << 30)
    assert [i["path"] for i in items] == [str(src)]
    _rc, notes, tree = run(items)
    assert notes == [] and (tree / "plain" / "f").exists()


async def test_monthly_follows_its_folder_not_only_its_name(bm, tmp_path, monkeypatch):
    units = tmp_path / "units"
    units.mkdir()
    monkeypatch.setattr(bm, "SYSTEMD_USER_DIR", units)
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a: (True, ""))
    monkeypatch.setattr(bm, "install_job_script_copy", lambda: (True, ""))
    monkeypatch.setattr(bm, "dr_space", lambda p: (0, None, 0, None))
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        got = {}
        app.push_screen = lambda scr, cb=None: got.update(cb=cb)
        app._menu_fns = lambda title, *a, **k: got.update(title=title)
        app._confirm = lambda t, b, l, fn, *a, **k: fn()

        def plan(name, d, mode="light"):
            app._dr_review({"dir": str(d)}, {"name": name, "mode": mode, "stage": "/var/tmp/bmdr-x", "items": [], "stacks": [], "syncs": [],
                                             "host_files": [], "ram": 2048, "store": str(tmp_path), "store_kind": "dir", "immich_ml": False,
                                             "sources": [{"label": "j", "kind": "restic"}]}, [])
            got["cb"]({"x": 1})
            return next(r for r in app.state["rehearsals"] if r["dir"] == str(d))

        def timers():
            return sorted(p.name for p in units.glob("*rehearsal*.timer"))
        one = {"name": "one", "dir": str(tmp_path / "a"), "monthly": True}
        bm.install_dr_timer(one, True)
        app.state["rehearsals"] = [one]
        # the same name in another folder: that timer is the first one's, and stays
        assert not plan("one", tmp_path / "b", "scratch").get("monthly") and len(timers()) == 1
        assert not plan("one", tmp_path / "b").get("monthly")
        # another name in the same folder: the timer goes along, the old one doesn't stay behind
        assert plan("two", tmp_path / "a").get("monthly") is True
        assert timers() == [bm.dr_timer_unit("two") + ".timer"]
        # a timer an earlier version forgot is this folder's own
        next(r for r in app.state["rehearsals"] if r["name"] == "two").pop("monthly")
        assert plan("two", tmp_path / "a").get("monthly") is True
        assert not plan("three", tmp_path / "a", "scratch").get("monthly") and timers() == []
