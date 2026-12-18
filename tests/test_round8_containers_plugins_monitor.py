"""Round 8 of the review: the container pages, the uptime monitor and the emergency kit. Each test runs the thing."""
import os
import shutil
import subprocess
import time
import types
import urllib.parse

import pytest

from conftest import load_bm

BM = load_bm()
ROOT = BM.Path(__file__).resolve().parents[1]
AS_ROOT = os.geteuid() == 0


def _cc():
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((ROOT / "modules" / "container_common.py").read_text(encoding="utf-8"), cc.__dict__)
    return cc


CC = _cc()


class FakeApp:
    """Just enough of the app for a container page: work runs at once, windows and messages are written down."""
    def __init__(self):
        self.state, self.remotes_list, self.screens, self.said, self.notes = {}, [], [], [], []
        self.ran, self.menus, self.asked = [], [], []

    def run_worker(self, fn, **_k):
        fn()

    def call_from_thread(self, fn, *a, **k):
        return fn(*a, **k)

    def set_status(self, *_a):
        pass

    def set_timer(self, *_a):
        pass

    def notify(self, text, **_k):
        self.notes.append(text)

    def push_screen(self, screen, then=None):
        self.screens.append((screen, then))

    def _result(self, _title, ok, text):
        self.said.append((ok, text))

    def _prime_sudo(self):
        return False

    def _confirm(self, title, body, _label, on_yes, *_a, **_k):
        self.asked.append((title + "\n" + body, on_yes))

    def _menu_fns(self, title, items):
        self.menus.append((title, items))

    def _engine_restore_run(self, title, cmd, env):
        self.ran.append((title, cmd, env))


@pytest.fixture
def page(monkeypatch):
    monkeypatch.setattr(BM, "save_state", lambda *_a, **_k: True)
    p = CC.Page(FakeApp(), "view-docker", "docker")
    p.eng.compose, p.eng.base, p.ready = ["docker", "compose"], ["docker"], True
    p.refresh = lambda *_a, **_k: None
    return p


def _down(name, folder, files):
    return {"name": name, "dir": str(folder), "files": str(files), "containers": [], "running": 0, "down": True}


# ---- 1 and x1: the clock ----

def _watch(monkeypatch, tmp_path, record, up=False):
    sent = []
    monkeypatch.setattr(BM, "WATCH_STATE", tmp_path / "watch-state.json")
    BM.WATCH_STATE.write_text(BM.json.dumps({"m1": record}))
    m = {"id": "m1", "name": "nas", "type": "tcp", "target": "127.0.0.1:1", "grace_min": 2, "repeat_h": 6, "every_min": 1}
    monkeypatch.setattr(BM, "load_state", lambda: {"monitors": [m]})
    monkeypatch.setattr(BM, "deliver_outbox", lambda *_a, **_k: 0)
    monkeypatch.setattr(BM, "watch_check", lambda _m: (up, "refused", None))

    def send(_state, title, _text, report=None, **_k):
        sent.append(title)
        report["sent"] = 1
        return []
    monkeypatch.setattr(BM, "send_notifications", send)
    return sent


def test_a_clock_that_was_ahead_never_stops_the_checks(tmp_path, monkeypatch):
    """last_check, down_since and last_alert noted while the clock was ahead: checked again at once, and the down alert
    comes after the normal wait."""
    t = time.time()
    ahead = t + 10 * 3600
    sent = _watch(monkeypatch, tmp_path, {"status": "up", "last_check": ahead, "up_since": ahead, "cert_checked": ahead})
    BM.run_watch()
    st = BM.load_watch_state()["m1"]
    assert st["status"] == "pending" and st["last_check"] <= time.time() and "cert_checked" not in st and not sent
    real = time.time
    monkeypatch.setattr(BM.time, "time", lambda: real() + 200)
    BM.run_watch()
    assert len(sent) == 1 and "is down" in sent[0]


def test_down_since_from_a_clock_that_was_ahead_still_alerts(tmp_path, monkeypatch):
    real = time.time
    sent = _watch(monkeypatch, tmp_path, {"status": "pending", "last_check": 0, "down_since": real() + 36000})
    BM.run_watch()
    monkeypatch.setattr(BM.time, "time", lambda: real() + 200)
    BM.run_watch()
    assert len(sent) == 1 and "is down" in sent[0]
    # ... and the reminders: last_alert ahead of now
    sent = _watch(monkeypatch, tmp_path, {"status": "down", "alerted": True, "down_since": real() - 99999,
                                          "last_alert": real() + 9e6, "last_check": 0})
    BM.run_watch()
    monkeypatch.setattr(BM.time, "time", lambda: real() + 200 + 7 * 3600)
    BM.run_watch()
    assert len(sent) == 1 and "still down" in sent[0]


def test_the_status_page_doesnt_freeze_when_the_clock_goes_back(monkeypatch):
    import threading
    import urllib.request
    n = []
    monkeypatch.setattr(BM, "status_data", lambda _s, **_k: n.append(1) or {"n": len(n)})
    srv = BM.make_status_server("127.0.0.1", 0, "pw", state_fn=dict)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real, mono = time.time, time.monotonic

    def ask():
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/status",
                                     headers={"Authorization": "Bearer pw"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as r:
            return BM.json.loads(r.read())["n"]
    try:
        assert ask() == 1 and ask() == 1
        monkeypatch.setattr(BM.time, "time", lambda: real() - 86400)
        monkeypatch.setattr(BM.time, "monotonic", lambda: mono() + 60)
        assert ask() == 2
    finally:
        monkeypatch.undo()
        srv.shutdown()
        srv.server_close()


def test_asking_twice_is_too_soon_whatever_the_clock_does(monkeypatch):
    st = {"status_web": {"actions": True}, "monitors": []}
    monkeypatch.setattr(BM, "status_cfg", lambda _s: {"actions": True, "act_report": True})
    monkeypatch.setattr(BM, "everything_report", lambda _s: ("fine", 0))
    recent = {}
    real = time.time
    assert BM.status_action(st, {"action": "report"}, recent)[0] == 200
    monkeypatch.setattr(BM.time, "time", lambda: real() + 9999)
    assert BM.status_action(st, {"action": "report"}, recent)[0] == 429


# ---- 12: an address with letters outside ASCII ----

def test_a_web_page_with_letters_outside_ascii_is_checked():
    import http.server
    import threading
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            got.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *_a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        for path in ("/Übersicht?tür=auf zu", "/already%20done?a=b%2Bc&d=1+2", "/plain"):
            up, why, _ms = BM.watch_check({"type": "http", "target": base + path})
            assert up, why
    finally:
        srv.shutdown()
        srv.server_close()
    assert urllib.parse.unquote(got[0]) == "/Übersicht?tür=auf zu"
    assert got[1:] == ["/already%20done?a=b%2Bc&d=1+2", "/plain"]


# ---- 6: the emergency kit ----

def _kit(monkeypatch, picks):
    monkeypatch.setattr(BM, "get_rclone_remotes_detailed", lambda *_a, **_k: [{"name": "gdrive:", "type": "drive"}])
    return BM.html.unescape(BM.emergency_kit_html({}, picks, "Sam", "Alex", False, "", ""))


def test_the_kit_names_the_programs_its_backups_need(monkeypatch):
    borg = ("borg", {"name": "b", "engine": "borg", "source": "/x", "repo": "/mnt/d/borg"})
    page = _kit(monkeypatch, [borg])
    step = page[page.index("<h2>1."):page.index("<h2>2.")]
    assert "Borg" in step and "WSL" in step and "restic" not in step and "rclone" not in step
    tar = ("tar", {"name": "t", "engine": "tar", "source": "/x", "repo": "gdrive:arch", "encrypt": True})
    kop = ("kopia", {"name": "k", "engine": "kopia", "source": "/x", "repo": "rclone:gdrive:kop"})
    page = _kit(monkeypatch, [tar, kop])
    step = page[page.index("<h2>1."):page.index("<h2>2.")]
    assert "kopia" in step and "gpg" in step and "rclone config" in step and "restic" not in step
    assert "rclone lsf gdrive:arch\n" in page and "rclone copy gdrive:arch/NEWEST-FILE ." in page
    assert "ls gdrive:arch\nmkdir" not in page.replace("rclone lsf gdrive:arch\nmkdir", "") and "-xpf gdrive:" not in page
    assert page.count("an rclone cloud account 'gdrive' (drive)") == 2
    assert "kopia repository connect rclone --remote-path=gdrive:kop" in page
    page = _kit(monkeypatch, [("restic", {"name": "r", "source": "/x", "repo": "/mnt/d/r"})])
    assert "restic.net" in page and "Borg" not in page and "rclone" not in page


def test_the_kits_commands_for_a_cloud_tar_bring_the_files_back(tmp_path, monkeypatch):
    """The page's own commands, pasted into a shell (rclone: a stand-in that reads a folder)."""
    src, arch, home, binp = (tmp_path / x for x in ("src", "arch", "home", "bin"))
    for d in (src, arch, home, binp):
        d.mkdir()
    (src / "a.txt").write_text("kept")
    subprocess.run(["tar", "-C", str(src), "-cf", str(arch / "job.tar"), "a.txt"], check=True)
    (binp / "rclone").write_text(f'#!/bin/sh\nif [ "$1" = lsf ]; then ls {arch}; else cp "{arch}/${{2##*/}}" "$3"; fi\n')
    (binp / "rclone").chmod(0o755)
    page = _kit(monkeypatch, [("tar", {"name": "t", "engine": "tar", "source": "/x", "repo": "gdrive:arch"})])
    cmd = page[page.index("<pre>") + 5:page.index("</pre>")].split("\n(a name")[0].replace("NEWEST-FILE", "job.tar")
    r = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, cwd=tmp_path,
                       env={**os.environ, "HOME": str(home), "PATH": f"{binp}:{os.environ['PATH']}"})
    assert r.returncode == 0, r.stderr
    assert (home / "Recovered" / "a.txt").read_text() == "kept"


# ---- 2: New Stack never writes over a .env ----

def test_new_stack_never_replaces_a_env(page, tmp_path):
    folder = tmp_path / "app"
    folder.mkdir()
    (folder / ".env").write_text("DB_PASSWORD=onlycopy\n")
    pulled = []
    page._with_plan = lambda image, then: pulled.append((image, then))
    page.new_stack()
    _form, go = page.app.screens.pop()
    v = {"name": "app", "image": "", "parent": str(tmp_path)}
    go(v)
    assert not pulled and page.app.said and ".env" in page.app.said[-1][1]
    # written while the image was being pulled
    (folder / ".env").unlink()
    page.edit_stack = lambda *_a, **_k: None
    go(v)
    (folder / ".env").write_text("DB_PASSWORD=onlycopy\n")
    plan = {"how": "", "env": {}, "keys": {}}
    pulled[-1][1](plan)
    assert (folder / ".env").read_text() == "DB_PASSWORD=onlycopy\n"
    assert os.listdir(folder) == [".env"] and "app" not in page._known()       # (no half-made stack)
    (folder / ".env").unlink()
    pulled[-1][1](plan)
    assert (folder / ".env").read_text().startswith("# Variables") and "app" in page._known()
    assert CC.find_compose_file(str(folder))


# ---- 3: a folder opened the way compose itself reads it ----

def _open(page, folder):
    page.edit_stack = lambda s, *_a: page.__dict__.setdefault("edited", []).append(s)
    page.open_folder()
    page.app.screens.pop()[1](str(folder))


def test_open_takes_the_override_file_and_the_name_in_env(page, tmp_path):
    d = tmp_path / "web"
    d.mkdir()
    (d / "compose.yaml").write_text("name: fromfile\nservices:\n  app:\n    image: nginx\n")
    (d / "docker-compose.override.yml").write_text("services:\n  app:\n    volumes:\n      - ./data:/data\n")
    (d / ".env").write_text('COMPOSE_PROJECT_NAME="prod"  # the real one\n')
    _open(page, d)
    files = f"{d}/compose.yaml,{d}/docker-compose.override.yml"
    assert page._known() == {"prod": {"dir": str(d), "files": files}}
    assert any("docker-compose.override.yml" in n for n in page.app.notes)
    cmd = page._compose(page.edited[-1], "up", "-d")
    assert cmd[cmd.index("-p") + 1] == "prod" and cmd.count("-f") == 2 and cmd[-3] == f"{d}/docker-compose.override.yml"


def test_open_refuses_what_it_cant_start_the_same_way(page, tmp_path):
    d = tmp_path / "web"
    d.mkdir()
    (d / "compose.yaml").write_text("services:\n  app:\n    image: nginx\n")
    for env, word in (("COMPOSE_FILE=compose.yaml:gpu.yaml\n", "COMPOSE_FILE"), ("COMPOSE_PROJECT_NAME=My App\n", "My App")):
        (d / ".env").write_text(env)
        _open(page, d)
        assert not page._known() and word in page.app.said[-1][1] and not hasattr(page, "edited")
    (d / ".env").write_text("COMPOSE_FILE=./compose.yaml\n")     # (only the file it would take anyway)
    _open(page, d)
    assert page._known() == {"web": {"dir": str(d), "files": f"{d}/compose.yaml"}}


def test_up_of_a_stack_remembered_without_its_override_asks(page, tmp_path):
    d = tmp_path / "web"
    d.mkdir()
    (d / "compose.yaml").write_text("services:\n  app:\n    image: nginx\n")
    s = _down("web", d, d / "compose.yaml")
    page._remember("web", str(d), s["files"])
    page._up(s, "up", "up", "-d")
    assert len(page.app.ran) == 1 and not page.app.menus         # (nothing beside it: as before)
    (d / "compose.override.yaml").write_text("services: {}\n")
    page._up(s, "up", "up", "-d")
    assert len(page.app.ran) == 1 and len(page.app.menus) == 1
    page.app.menus[0][1][1][1]()                                  # without it
    assert page.app.ran[-1][1].count("-f") == 1
    page.app.menus[0][1][0][1]()                                  # with it: remembered
    assert page.app.ran[-1][1].count("-f") == 2
    assert page._known()["web"]["files"].endswith("compose.override.yaml")
    page._up(s, "up", "up", "-d")
    assert len(page.app.menus) == 1 and len(page.app.ran) == 4
    # another name in .env: new, empty volumes — said first
    (d / ".env").write_text("COMPOSE_PROJECT_NAME=prod\n")
    s2 = _down("web", d, d / "compose.yaml")
    page._up(s2, "up", "up", "-d")
    assert len(page.app.ran) == 4 and "prod" in page.app.asked[-1][0]
    # one that runs has its files from its containers: never asked
    page._up({**s2, "down": False, "containers": [{}]}, "up", "up", "-d")
    assert len(page.app.ran) == 5


# ---- 4: back up every stack, without the ones that aren't here ----

def test_backup_all_leaves_out_what_isnt_here_and_says_so(page, tmp_path):
    a = tmp_path / "a"
    a.mkdir()
    (a / "compose.yaml").write_text("services: {}\n")
    page.stacks = [_down("a", a, a / "compose.yaml"),
                   {**_down("port", "/nope/data/compose/3", "/nope/data/compose/3/docker-compose.yml"), "dir_missing": True}]
    got = []
    page._backup_scan = lambda label, scopes, left="": got.append((scopes, left))
    page.backup_all()
    scopes, left = got[0]
    by = {k: (lbl, p) for lbl, k, p in scopes}
    assert by["files"][1] == [str(a / "compose.yaml")] and "WITHOUT port" in by["files"][0] and "1 files from 1" in by["files"][0]
    assert "port" in left and all("/nope" not in x for _l, k, p in scopes if k != "root" for x in p)
    # the tarball is really made
    page._tar_launch("all", by["files"][1], BM.LOCAL_SOURCE, str(tmp_path / "out"), "", False)
    _t, cmd, env = page.app.ran[-1]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(os.listdir(tmp_path / "out")) == 1
    page.stacks = page.stacks[1:]
    page.backup_all()
    assert len(got) == 1 or got[-1][0][0][1] == "root"


# ---- 5, 7: the compose editor's checks ----

MERGED = """x-common: &common
  image: nginx:1
  restart: always
services:
  app:
    <<: *common
    volumes:
      - type: bind
        source: ./a
        target: /a
      - type: bind
        source: ./b
        target: /b
  two: *common
"""


def test_valid_yaml_merges_and_long_mounts_arent_errors():
    assert [p for p in CC.lint_compose(MERGED) if p["sev"] == "❌"] == []
    # what is wrong is still found: the same key twice in one item, in one service; no image; a key compose doesn't know
    twice = MERGED.replace("        target: /b\n", "        target: /b\n        target: /c\n")
    assert [p["msg"] for p in CC.lint_compose(twice) if "defined twice" in p["msg"]]
    bad = "services:\n  app:\n    restart: always\n    ports:\n    - 80:80\n    ports:\n    - 81:81\n    bogus: 1\n"
    msgs = " ".join(p["msg"] for p in CC.lint_compose(bad) if p["sev"] == "❌")
    assert "services.app.ports" in msgs and "neither image" in msgs and "bogus" in msgs


def test_an_override_file_isnt_called_broken():
    over = "services:\n  app:\n    depends_on: [db]\n    networks:\n      - web\n    volumes:\n      - data:/data\n"
    assert [p for p in CC.lint_compose(over) if p["sev"] == "❌"]
    assert not [p for p in CC.lint_compose(over, partial=True) if p["sev"] == "❌"]


def test_env_values_over_several_lines():
    ok = 'KEY="-----BEGIN\nMIIab==\nno equals here\n-----END"\nB=2\n'
    assert CC.lint_env(ok) == [] and CC.parse_env_text(ok) == {"KEY": 1, "B": 5}
    open_ = CC.lint_env('A="never closed\nB="two"\n')
    assert len(open_) == 1 and "never closed" in open_[0]["msg"] and open_[0]["line"] == 1
    assert CC.env_setting("A=1\nexport A='x y' # c\n", "A") == "x y" and CC.env_setting("", "A") == ""


async def test_fix_all_leaves_the_user_choice_to_you(tmp_path):
    if CC.run_as_you("nginx:latest", "docker", False, 1000, 1000)["how"] != "user":
        pytest.skip("no user: tip for this image")
    from textual.app import App
    text = "version: '3'\nservices:\n  app:\n    imagee: nginx:latest\n    volumes:\n      - ./data:/data\n"
    pg = types.SimpleNamespace(eng=types.SimpleNamespace(name="docker", rootless=False, compose=[]))
    f = str(tmp_path / "compose.yaml")
    app = App()
    async with app.run_test(size=(160, 50)) as pilot:
        ed = CC.ComposeEditor(pg, {"name": "app", "dir": str(tmp_path)}, f, text, str(tmp_path / ".env"), "", [f])
        await app.push_screen(ed)
        for _ in range(2):      # (the image's name is put right first; then the tip is there)
            ed.on_button_pressed(types.SimpleNamespace(stop=lambda: None, button=types.SimpleNamespace(id="ce-fixall")))
            await pilot.pause()
        now = ed._texts()[0]
        assert "version:" not in now and "image: nginx" in now and "user:" not in now
        tips = [p for p in ed.problems if p["fix"]]
        assert len(tips) == 1
        ed._apply_fixes(tips)                                        # (🪄 Fix Selected still does it)
        assert "user:" in ed._texts()[0]


# ---- 8: the undo script of the move to Podman ----

@pytest.mark.skipif(not shutil.which("sh") or not shutil.which("realpath"), reason="needs a shell")
def test_the_podman_undo_script_holds_any_file_name(page, tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    odd = os.path.join(os.fsencode(d), b"caf\xe9 photo")
    try:
        with open(odd, "w") as fh:
            fh.write("x")
    except OSError:
        pytest.skip("this disk takes only UTF-8 names")
    monkeypatch.setattr(page.app, "_prime_sudo", lambda: True, raising=False)
    real = subprocess.run

    def run(cmd, *a, **k):
        if cmd[:2] == ["sudo", "-n"]:       # (find, as you — with every owner given as somebody else's)
            r = real(cmd[2:], *a, **k)
            me = f"{os.getuid()}:{os.getgid()}".encode()
            return types.SimpleNamespace(returncode=r.returncode, stderr=r.stderr, stdout=r.stdout.replace(me + b"\0", b"7:7\0"))
        return real(cmd, *a, **k)
    monkeypatch.setattr(CC.subprocess, "run", run)
    steps = []
    page._podman_steps = lambda s, info, pc, names, undo: steps.append(undo)
    page._podman_run(_down("app", d, d / "compose.yaml"), {"folders": [str(d)]}, ["podman-compose"], [])
    assert steps and not page.app.said
    monkeypatch.undo()
    binp = tmp_path / "bin"
    binp.mkdir()
    (binp / "chown").write_text(f'#!/bin/sh\nprintf "%s\\n" "$3" >> {tmp_path}/chowned\n')
    (binp / "chown").chmod(0o755)
    r = subprocess.run(["sh", steps[0]], capture_output=True, env={**os.environ, "PATH": f"{binp}:{os.environ['PATH']}"})
    assert r.returncode == 0, r.stderr
    assert odd in (tmp_path / "chowned").read_bytes().split(b"\n")
    os.unlink(steps[0])


def test_an_error_before_the_move_to_podman_is_said(page, tmp_path, monkeypatch):
    monkeypatch.setattr(page.app, "_prime_sudo", lambda: True, raising=False)

    def run(*_a, **_k):
        raise subprocess.TimeoutExpired("find", 1800)
    monkeypatch.setattr(CC.subprocess, "run", run)
    page._podman_steps = lambda *_a: pytest.fail("went on")
    page._podman_run(_down("app", tmp_path, ""), {"folders": [str(tmp_path)]}, ["podman-compose"], [])
    assert page.app.said and page.app.said[0][0] is False and "nothing was changed" in page.app.said[0][1]


def test_an_error_during_the_move_isnt_called_nothing_changed(page, tmp_path, monkeypatch):
    """The steps stop containers and give folders away: an error there isn't one "before anything changed"."""
    monkeypatch.setattr(page.app, "_prime_sudo", lambda: True, raising=False)

    def steps(*_a):
        raise RuntimeError("half-way")
    page._podman_steps = steps
    with pytest.raises(RuntimeError, match="half-way"):
        page._podman_run(_down("app", tmp_path, ""), {"folders": []}, ["podman-compose"], [])
    assert not any("nothing was changed" in text for _ok, text in page.app.said)


# ---- 9: what only root can look into ----

@pytest.mark.skipif(AS_ROOT, reason="root can look everywhere")
def test_backup_all_says_which_env_it_couldnt_look_for(page, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
        (d / "compose.yaml").write_text("services: {}\n")
    (a / ".env").write_text("PW=1\n")
    page.stacks = [_down("a", a, a / "compose.yaml"), _down("b", b, b / "compose.yaml")]
    got = []
    page._backup_scan = lambda _label, scopes, left="": got.append((scopes, left))
    page.backup_all()
    assert got[-1][1] == ""                  # (b has none: nothing to say)
    a.chmod(0)
    try:
        page.backup_all()
    finally:
        a.chmod(0o755)
    scopes, left = got[-1]
    assert str(a) in left and str(b) not in left and ".env" in left
    assert str(a / "compose.yaml") in scopes[0][2] and str(a / ".env") not in scopes[0][2]


@pytest.mark.skipif(AS_ROOT, reason="root can look everywhere")
def test_a_folder_you_cant_look_into_needs_root(page, tmp_path):
    shut = tmp_path / "volumes"
    (shut / "db" / "_data").mkdir(parents=True)
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine" / "f").write_text("hello")
    shut.chmod(0)
    got = {}
    page._backup_form = lambda _l, _s, info, left="": got.update(info)
    try:
        page._backup_scan("v", [("a", "vol", [str(shut / "db" / "_data")]), ("b", "dir", [str(tmp_path)]),
                                ("c", "data", [str(tmp_path / "mine")]), ("d", "gone", [str(tmp_path / "nope")])])
    finally:
        shut.chmod(0o755)
    assert got["vol"] == (-2, True) and got["dir"] == (-2, True)
    assert got["data"][0] >= 5 and got["data"][1] is False and got["gone"][1] is False


def test_the_form_says_so_and_ticks_sudo(page):
    page = CC.Page(page.app, "view-docker", "docker")
    page._backup_form("v", [("Volume v", "vol", ["/x"])], {"vol": (-2, True)}, "⚠️ Left out: port")
    form, go = page.app.screens.pop()
    said = repr(form.fields)
    assert "size unknown — some files only root can read" in said and "took too long" not in said and "Left out: port" in said
    go({"what": "vol", "how": "tar"})
    sudo = next(f for f in page.app.screens.pop()[0].fields if f.get("id") == "sudo")
    assert sudo["value"] is True


# ---- 10: one stack that fails to update ----

@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_update_all_ends_as_failed_when_one_failed(page, tmp_path):
    fake = tmp_path / "compose"
    fake.write_text('#!/bin/sh\ncase "$*" in *"-p b "*) exit 1;; esac\necho "ran $*"\n')
    fake.chmod(0o755)
    page.eng.compose = [str(fake)]
    stacks = [{**_down(n, "", ""), "running": 1} for n in ("a", "b", "c")]

    def go(which):
        page.update_all(which)
        page.app.asked.pop()[1]()
        return subprocess.run(page.app.ran.pop()[1], capture_output=True, text=True)
    r = go(stacks)
    assert r.returncode == 1 and "ran -p c up -d" in r.stdout and r.stdout.rstrip().endswith("Not updated: b")
    assert go([stacks[0], stacks[2]]).returncode == 0
    two = go([stacks[1], {**stacks[1]}])
    assert "Not updated: b, b" in two.stdout


# ---- 11: a byte that isn't UTF-8 ----

def test_a_file_that_isnt_utf8_isnt_opened_for_editing(page, tmp_path):
    (tmp_path / "compose.yaml").write_text("services: {}\n")
    (tmp_path / ".env").write_bytes(b"PW=caf\xe9\n")
    s = _down("app", tmp_path, tmp_path / "compose.yaml")
    page.edit_stack(s)
    assert not page.app.screens and ".env" in page.app.said[-1][1] and "UTF-8" in page.app.said[-1][1]
    assert CC.read_text(str(tmp_path / ".env"))[0] == "PW=caf�\n"       # (only looked at: as before)
    (tmp_path / ".env").write_text("PW=café\n", encoding="utf-8")
    page.edit_stack(s)
    assert len(page.app.screens) == 1


@pytest.mark.skipif(AS_ROOT, reason="root reads it directly")
def test_the_sudo_way_of_reading_says_it_too(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_bytes(b"PW=caf\xe9\n")
    f.chmod(0)
    monkeypatch.setattr(CC.subprocess, "run", lambda *_a, **_k: types.SimpleNamespace(returncode=0, stdout=b"PW=caf\xe9\n"))
    assert CC.read_text(str(f), strict=True) == (None, CC.NOT_UTF8)
    assert CC.read_text(str(f)) == ("PW=caf�\n", "")


# ---- r2-containers-3: 🕘 Earlier Versions lists only the files open in this editor ----

async def test_earlier_versions_are_only_of_the_files_open_here(tmp_path):
    from textual.app import App
    pg = types.SimpleNamespace(eng=types.SimpleNamespace(name="docker", rootless=False, compose=[]))
    f = str(tmp_path / "compose.yaml")
    stack = {"name": "two-files", "dir": str(tmp_path)}
    CC.save_history("docker", "two-files", str(tmp_path / "compose.override.yaml"), "services: {override: 1}\n")
    CC.save_history("docker", "two-files", f, "services: {base: 1}\n")
    app = App()
    async with app.run_test(size=(160, 50)) as pilot:
        ed = CC.ComposeEditor(pg, stack, f, "services: {}\n", str(tmp_path / ".env"), "", [f])
        await app.push_screen(ed)
        await pilot.pause()
        got = []
        ed.app.push_screen = lambda scr, cb=None: got.append((scr, cb))
        ed._history()
        opts = [o for x in got[0][0].fields if x.get("kind") == "select" for o in x["options"]]
        assert opts and all(os.path.basename(v).startswith("compose.yaml.") for _l, v in opts), opts
        got[0][1]({"f": opts[0][1]})
        assert "base: 1" in ed._texts()[0]


# ---- r2-containers-8: ♻ Restore of a stack that's down asks about an override file first, as ▶ Up does ----

def test_restore_of_a_stack_remembered_without_its_override_asks(page, tmp_path, monkeypatch):
    d = tmp_path / "web"
    d.mkdir()
    (d / "compose.yaml").write_text("services:\n  app:\n    image: nginx\n")
    (d / "compose.override.yaml").write_text("services:\n  app:\n    volumes:\n      - ./data:/data\n")
    s = _down("web", d, d / "compose.yaml")
    page._remember("web", str(d), s["files"])
    restored = []
    page.app._stack_restore = lambda st, base, cmd: restored.append(cmd)
    monkeypatch.setattr(page, "_sel", lambda *_a: s)
    fn = next(f for label, f in page.stack_menu() if label.startswith("♻ Restore"))
    fn()
    assert not restored and len(page.app.menus) == 1 and "Restore it with" in page.app.menus[0][1][0][0]
    page.app.menus[0][1][0][1]()                                   # with it
    assert restored and restored[-1].count("-f") == 2 and restored[-1][restored[-1].index("-f", restored[-1].index("-f") + 1) + 1].endswith("compose.override.yaml")
