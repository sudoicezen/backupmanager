"""📂 Other Files… in a stack's editor (owner, 2026-12-22): the settings files a stack's containers use from its folder -
for Pangolin config/config.yml and Traefik's files - opened, checked before saving, the version before kept, and only
the containers that use the file restarted."""
import os
import types

import pytest

from test_round8_containers_plugins_monitor import BM, CC, page  # noqa: F401  (page: the fixture)


def _pangolin(d):
    """A folder laid out like Pangolin's (its own docs: config/, config/traefik/, config/letsencrypt/, config/db/)."""
    (d / "config" / "traefik").mkdir(parents=True)
    (d / "config" / "letsencrypt").mkdir()
    (d / "config" / "db").mkdir()
    (d / "config" / "logs").mkdir()
    (d / "docker-compose.yml").write_text("services:\n  pangolin:\n    image: fosrl/pangolin\n")
    (d / ".env").write_text("A=1\n")
    (d / "config" / "config.yml").write_text("app:\n  dashboard_url: https://pangolin.example.invalid\n")
    (d / "config" / "traefik" / "traefik_config.yml").write_text("entryPoints:\n  web:\n    address: ':80'\n")
    (d / "config" / "traefik" / "dynamic_config.yml").write_text("http:\n  routers: {}\n")
    (d / "config" / "letsencrypt" / "acme.json").write_text('{"letsencrypt": {}}')
    (d / "config" / "db" / "db.sqlite").write_bytes(b"SQLite format 3\0" + b"x" * 100)
    (d / "config" / "logs" / "pangolin.log").write_text("started\n")
    (d / "config" / "big.yml").write_text("a: " + "x" * (300 * 1024) + "\n")
    (d / "config" / "blob.dat").write_bytes(b"ab\0cd")
    (d / "config" / "server.key").write_text("-----BEGIN PRIVATE KEY-----\n")
    return [("pangolin", str(d / "config")), ("gerbil", str(d / "config")), ("traefik", str(d / "config" / "traefik")),
            ("traefik", str(d / "config" / "letsencrypt")), ("traefik", "/etc/localtime")]


def test_the_files_a_stack_uses_from_its_folder(tmp_path):
    d = tmp_path / "pangolin"
    d.mkdir()
    binds = _pangolin(d)
    got = {e["rel"]: e for e in CC.stack_settings_files(str(d), binds, {str(d / "docker-compose.yml"), str(d / ".env")})}
    assert set(got) == {"config/config.yml", "config/traefik/traefik_config.yml", "config/traefik/dynamic_config.yml",
                        "config/letsencrypt/acme.json", "config/server.key"}, sorted(got)      # (no db, logs, big or binary file)
    assert got["config/config.yml"]["services"] == ["pangolin", "gerbil"] and not got["config/config.yml"]["locked"]
    assert got["config/traefik/dynamic_config.yml"]["services"] == ["pangolin", "gerbil", "traefik"]
    assert got["config/letsencrypt/acme.json"]["locked"] and got["config/server.key"]["locked"]
    # a file mounted as itself, and a stack that's down (no containers: its folder, without the compose file and .env)
    one = CC.stack_settings_files(str(d), [("app", str(d / "config" / "config.yml"))])
    assert [(e["rel"], e["single"], e["services"]) for e in one] == [("config/config.yml", True, ["app"])]
    down = {e["rel"] for e in CC.stack_settings_files(str(d), [], {str(d / "docker-compose.yml"), str(d / ".env")})}
    assert "config/config.yml" in down and "docker-compose.yml" not in down and ".env" not in down
    # a link out of the folder is never followed, and nothing outside it is listed
    os.symlink("/etc", d / "config" / "etc-link")
    (d / "config" / "passwd.yml").symlink_to("/etc/passwd")
    assert not [e for e in CC.stack_settings_files(str(d), binds) if not e["path"].startswith(str(d))]


def test_each_kind_of_file_is_read_as_what_it_is():
    assert CC.settings_check("a.yml", "a: 1\nb: [2]\n")[0] == "ok"
    state, msg = CC.settings_check("a.yaml", "a: 1\n  b: 2\n")
    assert state == "bad" and msg.startswith("line 2"), msg
    assert CC.settings_check("a.yml", "---\na: 1\n---\nb: 2\n")[0] == "ok"           # (two documents in one file)
    assert CC.settings_check("a.json", '{"a": 1,}')[0] == "bad" and CC.settings_check("a.json", '{"a": 1}')[0] == "ok"
    assert CC.settings_check("a.toml", "a = 1\n")[0] in ("ok", "unchecked") and CC.settings_check("a.conf", "x")[0] == "unchecked"
    # two config.yml in different folders keep their versions apart
    assert CC.settings_history_key("config/config.yml") != CC.settings_history_key("config/traefik/config.yml")


class _Shown:
    def __init__(self):
        self.said, self.asked, self.notes = [], [], []


def _app_class():
    from textual.app import App

    class A(App):
        rec = _Shown()

        def _result(self, title, ok, text):
            self.rec.said.append((ok, text))

        def _confirm(self, title, body, label, on_yes, *a, **k):
            self.rec.asked.append((title, body, on_yes))

        def _prime_sudo(self):
            return False
    return A


async def test_open_edit_save_and_restart_the_whole_way(page, tmp_path, monkeypatch):  # noqa: F811
    d = tmp_path / "pangolin"
    d.mkdir()
    binds = _pangolin(d)
    monkeypatch.setattr(CC, "history_dir", lambda eng, stack: tmp_path / "hist" / stack)
    s = {"name": "pangolin", "dir": str(d), "files": str(d / "docker-compose.yml"), "running": 3,
         "containers": [{"name": n} for n in ("pangolin", "gerbil", "traefik")]}
    page.eng.inspect = lambda *names: [{"Config": {"Labels": {"com.docker.compose.service": svc}},
                                        "Mounts": [{"Type": "bind", "Source": src}]} for svc, src in binds]
    ran = []
    page._stack_cmd = lambda st, title, *args: ran.append(args)
    # 📂 in the compose editor → the list → Open
    page.other_files(s)
    form, cb = page.app.screens[-1]
    opts = [o for f in form.fields if f.get("kind") == "select" for o in f["options"]]
    labels = {v: label for label, v in opts}
    assert "config/db/db.sqlite" not in labels and labels["config/letsencrypt/acme.json"].startswith("🔒")
    cb({"f": "config/letsencrypt/acme.json"})                       # (a locked one says why, and isn't opened)
    assert page.app.said[-1][0] is False and "isn't opened here" in page.app.said[-1][1]
    n = len(page.app.screens)
    cb({"f": "config/traefik/dynamic_config.yml"})
    ed = page.app.screens[-1][0]
    assert len(page.app.screens) == n + 1 and isinstance(ed, CC.StackFileEditor)
    f = d / "config" / "traefik" / "dynamic_config.yml"
    os.chmod(f, 0o640)
    A = _app_class()
    app = A()
    async with app.run_test(size=(160, 50)) as pilot:
        page.app.screens.clear()
        await app.push_screen(ed)
        await pilot.pause()
        ta = ed.query_one("#sf-text", BM.TextArea)
        press = lambda bid: ed.on_button_pressed(types.SimpleNamespace(stop=lambda: None, button=types.SimpleNamespace(id=bid)))  # noqa: E731
        # broken YAML is asked about, and not saved unless you say so
        ta.load_text("http:\n  routers: {}\n    oops: 1\n")
        await pilot.pause()
        press("sf-save")
        assert app.rec.asked and "doesn't read" in app.rec.asked[-1][0]
        assert f.read_text() == "http:\n  routers: {}\n"
        # a good change: saved in place (its mode kept), the version before kept, only the users of the file restarted
        ta.load_text("http:\n  routers:\n    web: {}\n")
        await pilot.pause()
        press("sf-restart")
        await pilot.pause()
        assert f.read_text() == "http:\n  routers:\n    web: {}\n" and (os.stat(f).st_mode & 0o777) == 0o640
        kept = list((tmp_path / "hist" / "pangolin").glob(CC.settings_history_key("config/traefik/dynamic_config.yml") + ".*"))
        assert len(kept) == 1 and kept[0].read_text() == "http:\n  routers: {}\n"
        assert ran == [("restart", "pangolin", "gerbil", "traefik")], ran
    # leaving with unsaved changes asks first
    app2 = A()
    async with app2.run_test(size=(160, 50)) as pilot:
        page.other_files(s)
        page.app.screens[-1][1]({"f": "config/config.yml"})
        ed2 = page.app.screens[-1][0]
        await app2.push_screen(ed2)
        await pilot.pause()
        ed2.query_one("#sf-text", BM.TextArea).load_text("app: {}\n")
        await pilot.pause()
        app2.rec.asked.clear()
        ed2.on_button_pressed(types.SimpleNamespace(stop=lambda: None, button=types.SimpleNamespace(id="sf-other")))
        assert app2.rec.asked and "Leave without saving" in app2.rec.asked[-1][0]
        assert "dashboard_url" in (d / "config" / "config.yml").read_text()


def test_the_compose_editor_has_the_button():
    src = (CC.__dict__["ComposeEditor"].compose.__code__.co_consts)
    assert any("📂 Other Files" in str(c) for c in src)


@pytest.mark.parametrize("name,locked", [("acme.json", True), ("tls.key", True), ("ca.pem", True), ("config.yml", False)])
def test_keys_are_never_opened(name, locked):
    assert bool(CC.settings_locked("/x/" + name)) == locked
