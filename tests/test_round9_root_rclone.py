"""Round 9, root-rclone: what root may use from an rclone config, or from RCLONE_CONFIG_* in a plan's environment, is an allow-list read the way rclone
reads it. Everything else is asked about once; what runs a program is refused; what root runs already goes on until you decide."""
import asyncio
import json
import os
import re
import shutil
import subprocess

import pytest
from conftest import load_bm
from test_round8_backrest_root import plan_of
from test_screens import close_popups

BM = load_bm()
NEW = "brand_new_option"
APPROVED = "ROOT_RCLONE_AGREED"


@pytest.fixture(autouse=True)
def own_list(tmp_path, monkeypatch):
    """Root's list of allowed settings: a file here, written without sudo. What was said yes to: forgotten after each test."""
    monkeypatch.setattr(BM, APPROVED, tmp_path / "rclone.agreed")
    monkeypatch.setattr(BM, "ROOT_RCLONE_OK", set())

    def write(data, dest, mode, keep_bak=""):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return True, ""
    monkeypatch.setattr(BM, "_sudo_install_bytes", write)


def conf(*lines, name="nas"):
    return "\n".join([f"[{name}]", *lines]).encode() + b"\n"


def dump(tmp_path, data):
    f = tmp_path / "dump.conf"
    f.write_bytes(data)
    env = {k: v for k, v in os.environ.items() if not k.startswith("RCLONE_")}
    r = subprocess.run(["rclone", "--config", str(f), "config", "dump"], capture_output=True, text=True, env=env, timeout=60)
    return json.loads(r.stdout) if r.returncode == 0 else None


# ---------- read as rclone reads it ----------
SPELLED = [b"k = v", b"k: v", b"k : `v`", b'k = """v"""', b'k = "v"', b"k = 'v'", b"k = `v` rest", b"k = `v`t`", b'k = """"', b"k = `", b"k = ``", b"k =",
           b'"k" = v', b"`k b` = v", b'"""k""" = v', b'"k=1" = v', b'"k" x = v', b"- = v", b"k=a=b:c", b"k = a\rssh = y", b"k = v\r", b"\tk\v=\fv ",
           "k =\u00a0v\u00a0".encode(), b"k = v\x1f", b"#k = v", b"; k = v", b"  # k = v", b"K = v", b"k = a\nk = b", b"k = v ; not a comment",
           b"[b]\nk = v", b"[ b ]\nk = v", b"k = `  v `",
           # (rclone stops at these)
           b"[]", b"k", b"= v", b"k = `v", b'"k = v', b"[b] ; x", b"[]\nk = v", b'k = """v', b"`k` v"]


@pytest.mark.parametrize("line", SPELLED)
def test_the_reader_agrees_with_rclone(tmp_path, line):
    if not shutil.which("rclone"):
        pytest.skip("needs rclone")
    data = b"[nas]\ntype = sftp\n" + line + b"\n"
    want = dump(tmp_path, data)
    try:
        got = {}
        for _n, remote, key, val, _left in BM.rclone_conf_read(data.decode()):
            got.setdefault(remote, {})["#1" if key == "-" else key] = val
    except ValueError:
        got = None
    assert got == (want and {r: kv for r, kv in want.items() if kv})
    if want is None:       # (said, with the line, instead of a root job that fails at every run)
        assert "can't read its line" in BM.root_conf_problem(data)


# ---------- the usual providers ----------
USUAL = {
    "google drive": ["type = drive", "client_id = x", "client_secret = y", "scope = drive", "team_drive =", "root_folder_id =", "shared_with_me = true",
                     'token = {"access_token":"a,b:c","expiry":"2026-01-01T00:00:00Z"}'],
    "onedrive": ["type = onedrive", "region = global", "drive_id = 1", "drive_type = personal", 'token = {"a":"b"}'],
    "dropbox": ["type = dropbox", "client_id = x", "client_secret = y", 'token = {"a":"b"}'],
    "b2": ["type = b2", "account = a", "key = k", "hard_delete = true"],
    "s3": ["type = s3", "provider = AWS", "access_key_id = a", "secret_access_key = b", "region = eu", "location_constraint =", "acl = private",
           "storage_class = GLACIER", "server_side_encryption = AES256", "endpoint = s3.example.com", "no_check_bucket = true"],
    "sftp": ["type = sftp", "host = h", "user = u", "port = 22", "pass = OBSCURED", "key_use_agent = true", "shell_type = unix", "md5sum_command = md5sum",
             "sha1sum_command = sha1sum", "sha256sum_command = sha256sum", "xxh128sum_command = xxh128sum", "server_command = sudo sftp-server",
             "disable_hashcheck = false", "set_modtime = false", "use_insecure_cipher = false", "ask_password = false"],
    "webdav": ["type = webdav", "url = https://cloud.example.com/remote.php/dav/files/me", "vendor = nextcloud", "user = u", "pass = p", "bearer_token ="],
    "smb": ["type = smb", "host = nas", "user = u", "pass = p", "domain = WORKGROUP"],
    "ftp": ["type = ftp", "host = h", "user = u", "pass = p", "explicit_tls = true", "concurrency = 4"],
    "pcloud": ["type = pcloud", "hostname = eapi.pcloud.com", 'token = {"a":"b"}'],
    "mega": ["type = mega", "user = u", "pass = p", "session_id = s", "master_key = m"],
    "jottacloud": ["type = jottacloud", "configVersion = 1", "client_id = jottacli", "client_secret =", "tokenURL = https://id.example.com/t",
                   'token = {"a":"b"}', "device = Jotta", "mountpoint = Archive"],
    "protondrive": ["type = protondrive", "username = u", "password = p", "2fa =", "client_uid = u", "client_access_token = a", "client_refresh_token = r",
                    "client_salted_key_pass = k"],
    "box": ["type = box", "box_sub_type = user", 'token = {"a":"b"}'],
    "azureblob": ["type = azureblob", "account = a", "key = k", "access_tier = Cool"],
    "gcs": ["type = google cloud storage", "project_number = 1", "bucket_policy_only = true", "location = eu", 'service_account_credentials = {"a":"b"}'],
    "swift": ["type = swift", "env_auth = false", "user = u", "key = k", "auth = https://x.example.com/v3", "tenant = t", "region = r"],
    "storj": ["type = storj", "access_grant = x"],
    "koofr": ["type = koofr", "provider = koofr", "user = u", "password = p"],
    "seafile": ["type = seafile", "url = https://x.example.com", "user = u", "pass = p", "2fa = false", "library = L", "auth_token = t"],
    "icloud": ["type = iclouddrive", "apple_id = a", "password = p", "cookies = c", "trust_token = t"],
    "crypt": ["type = crypt", "remote = nas:Photos, 2024", "password = p", "password2 = q", "filename_encryption = standard", "directory_name_encryption = true"],
    "union": ["type = union", 'upstreams = nas:/x:ro "my nas:/y z" /mnt/z:nc', "create_policy = epmfs", "action_policy = all", "search_policy = ff"],
    "combine": ["type = combine", 'upstreams = "one=nas:a, b" two=secret:'],
    "alias": ["type = alias", "remote = /mnt/My, old:disk"],
    "chunker": ["type = chunker", "remote = nas:x", "chunk_size = 1G", "hash_type = md5"],
    "compress": ["type = compress", "remote = nas:x", "mode = gzip", "level = -1"],
    "hasher": ["type = hasher", "remote = nas:x", "hashes = md5", "max_age = off"],
    "local": ["type = local", "nounc = true", "copy_links = true"],
    "speed lines": ["type = sftp", "host = h", "global.transfers = 8", "global.bwlimit = 10M", "override.disable_http2 = true", "description = my NAS"],
}


@pytest.mark.parametrize("kind", USUAL)
def test_the_usual_kinds_go_without_a_question(kind):
    data = conf(*USUAL[kind])
    assert BM.root_conf_check(data) == (None, []) and BM.root_conf_check(data.replace(b"\n", b"\r\n")) == (None, [])
    # … and the same remote in a plan's environment, also when its name ends like a setting or has SSH in it
    env = {f"RCLONE_CONFIG_{n}_{k.strip().upper()}": v.strip() for n in ("NAS", "MY_SSH", "OLD_REMOTE")
           for k, v in (ln.split("=", 1) for ln in USUAL[kind]) if "." not in k}
    assert BM.root_env_check(env) == (None, []), kind
    assert BM.br_flags_problem([{"env": {**env, "RCLONE_BWLIMIT": "10M", "RCLONE_BWLIMIT_FILE": "1M", "RCLONE_CONFIG_PASS": "x/y",
                                         "RCLONE_AZUREBLOB_CLIENT_CREDENTIALS": "false", "TZ": "UTC"}}]) is None


def test_every_option_of_this_rclone_is_known_or_left_out_on_purpose():
    """rclone's own list: an option that's neither known nor left out on purpose is a new one, and is asked about."""
    if not shutil.which("rclone"):
        pytest.skip("needs rclone")
    r = subprocess.run(["rclone", "version"], capture_output=True, text=True)
    m = re.search(r"v1\.(\d+)", r.stdout)
    if not m or int(m.group(1)) > 76:
        pytest.skip("a newer rclone than the list was made from")
    prov = json.loads(subprocess.run(["rclone", "config", "providers"], capture_output=True, text=True, check=True).stdout)
    names = {o["Name"] for p in prov for o in p["Options"]}
    kinds = {n: BM.root_setting_verdict(n, "")[0] for n in names}
    assert {n for n, k in kinds.items() if k == "no"} == {n for n in ("ssh", "bearer_token_command") if n in names}
    assert {n for n, k in kinds.items() if k == "ask"} <= {"db_path", "chunk_path", "tmp_upload_path", "unix_socket", "kerberos_ccache"}


# ---------- a program never goes, however it's written ----------
def quoted(v):
    return [v, f"`{v}`", f'"""{v}"""', f"`{v}` x"]


def test_a_file_that_names_a_program_is_seen_in_every_spelling(tmp_path, monkeypatch):
    creds = tmp_path / "creds"
    creds.write_text("[default]\nCredential_Process = /bin/x\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("shared_credentials_file", "config_file", "override.shared_credentials_file"):
        for val in [*quoted(str(creds)), *quoted(str(creds)[1:]), "~/creds", "`~/creds`", "$HOME/creds", "${HOME}/creds", "$OTHER/creds", "`/${UNSET}x`"]:
            for sep in (" = ", ": "):
                data = conf("type = s3", f"{key}{sep}{val}")
                why, asks = BM.root_conf_check(data)
                assert why and not asks, data
    assert BM.root_env_check({"RCLONE_CONFIG_A_SHARED_CREDENTIALS_FILE": str(creds)[1:]})[0]
    for k in ("AWS_SHARED_CREDENTIALS_FILE", "RCLONE_S3_SHARED_CREDENTIALS_FILE"):
        for v in (str(creds), str(creds)[1:]):
            assert BM.br_flags_problem([{"env": {k: v}}]), (k, v)


def test_program_settings_are_refused_with_no_question(tmp_path):
    for key in ("ssh", "SSH", "override.ssh", "bearer_token_command", "metadata_mapper", "global.metadata_mapper", "global.password_command",
                "some_new_command", "helper_program"):
        for val in quoted("/home/alex/x"):
            why, asks = BM.root_conf_check(conf("type = sftp", f"{key} = {val}", f"{NEW} = 1"))
            assert why and "program" in why and not asks, key
    for k in ("RCLONE_CONFIG_NAS_SSH", "RCLONE_CONFIG_MY_NAS_SSH", "RCLONE_CONFIG_NAS_BEARER_TOKEN_COMMAND", "RCLONE_CONFIG_X_SOME_NEW_COMMAND"):
        why, asks = BM.root_env_check({k: "/home/alex/x"})
        assert why and not asks and BM.br_flags_problem([{"env": {k: "/home/alex/x"}}]), k
    evil = ':sftp,host=h,ssh="/home/alex/x":/p'
    for k in ("RCLONE_CONFIG_NAS_REMOTE", "RCLONE_CONFIG_NAS_REMOTES", "RCLONE_CONFIG_NAS_UPSTREAMS", "RCLONE_ALIAS_REMOTE", "RCLONE_UNION_UPSTREAMS"):
        why = BM.br_flags_problem([{"env": {k: evil}}])
        assert why and "/home/alex/x" not in why, k
        assert BM.br_flags_problem([{"env": {k: "other:folder"}}]) is None, k


def test_every_way_into_a_root_plan_refuses_it(tmp_path):
    """Native, imported (its old saved shape, with maps) and merged plans: one rule."""
    for env in ({"RCLONE_CONFIG_NAS_REMOTE": ":sftp,ssh=/x:/p"}, {"OPENSSL_CONF": str(tmp_path / "o.cnf")}, {"OPENSSL_MODULES": str(tmp_path)},
                {"RCLONE_PLUGIN_PATH": "/x"}, {"KRB5_CONFIG": "home/alex/k"}, {f"RCLONE_CONFIG_NAS_{NEW.upper()}": "1"}):
        (tmp_path / "o.cnf").write_text("")
        for job in (plan_of("p", env=env), plan_of("p", env=env, real_paths=True), plan_of("p", merged_plans=[plan_of("q", env=env)])):
            assert next(iter(env)) in (BM.br_plan_problem(job) or ""), env


# ---------- an encrypted config ----------
def locked(tmp_path, data, pw="pw-of-plan"):
    f = tmp_path / "enc.conf"
    f.write_bytes(data)
    env = {k: v for k, v in os.environ.items() if not k.startswith("RCLONE_")}
    r = subprocess.run(["rclone", "--config", str(f), "config", "encryption", "set", "--password-command", f"echo {pw}"], capture_output=True, env=env, timeout=60)
    if r.returncode != 0 or b"RCLONE_ENCRYPT_V0" not in f.read_bytes():
        pytest.skip("this rclone can't encrypt a config without a question")
    return f.read_bytes()


def test_an_encrypted_config_is_looked_at_or_refused(tmp_path, monkeypatch):
    if not shutil.which("rclone"):
        pytest.skip("needs rclone")
    monkeypatch.delenv("RCLONE_CONFIG_PASS", raising=False)
    monkeypatch.setattr(BM, "RCLONE_PASS_FILE", tmp_path / "none")
    evil = locked(tmp_path, conf("type = sftp", "ssh = /home/alex/x"))
    assert "couldn't be opened" in BM.root_conf_problem(evil)
    assert "run a program" in BM.root_conf_problem(evil, "pw-of-plan")
    # a plan brings the password itself: what it opens is looked at before root's copy is made
    cf = tmp_path / "rclone.conf"
    cf.write_bytes(evil)
    ok, why = BM.br_ensure_root_files(plan_of("p", rclone_conf=str(cf), env={"RCLONE_CONFIG_PASS": "pw-of-plan"}))
    assert not ok and "run a program" in why
    fine = locked(tmp_path, conf("type = sftp", "host = h"))
    assert BM.root_conf_problem(fine, "pw-of-plan") is None
    (tmp_path / "none").write_text("pw-of-plan\n")      # (the password stored for jobs)
    assert BM.root_conf_problem(fine) is None and "run a program" in BM.root_conf_problem(evil)
    odd = locked(tmp_path, conf("type = sftp", f"{NEW} = 1"))
    assert BM.root_conf_check(odd) == (None, [("nas", NEW, "1")])


# ---------- anything else: asked about once ----------
def test_a_yes_is_for_one_remote_setting_and_value():
    data = conf("type = sftp", f"{NEW} = `a secret`")
    why, asks = BM.root_conf_check(data)
    assert why is None and asks == [("nas", NEW, "a secret")]
    text = BM.root_conf_problem(data)
    assert NEW in text and "remote nas" in text and "a secret" not in text and "Rewrite All Job Files" in text
    BM.ROOT_RCLONE_OK.add(BM.rclone_setting_id(*asks[0]))
    assert BM.root_conf_problem(data) is None
    assert BM.rclone_agreed_save()[0]
    BM.ROOT_RCLONE_OK.clear()         # (the app started again: root's own list remembers)
    assert BM.root_conf_problem(data) is None
    assert "a secret" not in getattr(BM, APPROVED).read_text()
    assert BM.root_conf_problem(conf("type = sftp", f"{NEW} = changed")) and BM.root_conf_problem(conf(f"{NEW} = a secret", name="other"))
    # (one that isn't known and ends in _file may be no path: yours to say, not refused; a name that isn't text doesn't break the message)
    assert BM.root_conf_check(conf("type = sftp", "odd_file = 10M")) == (None, [("nas", "odd_file", "10M")])
    BM.root_conf_problem(b"[n\xff]\nzz\xff = 1\n").encode()
    # a yes to one thing never lets a program through
    BM.ROOT_RCLONE_OK.add(BM.rclone_setting_id("nas", "ssh", "/x"))
    assert "program" in BM.root_conf_problem(conf("type = sftp", "ssh = /x"))
    # the same for a plan's environment
    env = {f"RCLONE_CONFIG_NAS_{NEW.upper()}": "1"}
    assert BM.root_env_check(env)[1] == [("", *next(iter(env.items())))] and "Rewrite All Job Files" in BM.br_plan_problem(plan_of("p", env=env))
    BM.ROOT_RCLONE_OK.add(BM.rclone_setting_id("", *next(iter(env.items()))))
    assert BM.br_plan_problem(plan_of("p", env=env)) is None


def root_sync(tmp_path, monkeypatch, data):
    """A root sync that's there already, with root's earlier script and copy of the config."""
    lib, st = tmp_path / "lib", tmp_path / "state"
    cf = tmp_path / "rclone.conf"
    cf.write_bytes(data)
    monkeypatch.setattr(BM, "ROOT_LIB_DIR", lib)
    monkeypatch.setattr(BM, "ROOT_SYNC_STATE_DIR", st)
    monkeypatch.setattr(BM, "ROOT_RCLONE_CONFIG", st / "rclone.conf")
    monkeypatch.setattr(BM, "ROOT_RCLONE_PASS", st / "rclone.pass")
    monkeypatch.setattr(BM, "rclone_config_path", lambda: cf)
    monkeypatch.setattr(BM, "root_rclone_bin", lambda: shutil.which("rclone"))
    monkeypatch.setattr(BM, "install_outbox", lambda force=False: (True, ""))
    monkeypatch.setattr(BM, "copy_pins_for_root", lambda places: None)
    for d in (lib, st, tmp_path / "a", tmp_path / "b"):
        d.mkdir()
    job = {"id": "old", "source": str(tmp_path / "a"), "dest": str(tmp_path / "b"), "mode": "oneway", "trigger": "cron-root", "schedule": "0 3 * * *",
           "scheduler": "timer", "script_path": str(lib / "rclone-sync-old.sh")}
    (lib / "rclone-sync-old.sh").write_text("earlier script")
    (st / "rclone.conf").write_text("earlier copy")
    state = BM.load_state()
    state["syncs"] = [job]
    return state, job


def test_an_existing_root_sync_goes_on_and_says_why(tmp_path, monkeypatch):
    state, job = root_sync(tmp_path, monkeypatch, conf("type = sftp", f"{NEW} = 1"))
    down = []
    monkeypatch.setattr(BM, "teardown_sync_job", lambda *a, **k: down.append(a) or [])
    ok, msg = BM.apply_sync_job(state, job)
    assert not ok and NEW in msg and "goes on as before" in msg and "Rewrite All Job Files" in msg
    assert not down and (tmp_path / "lib/rclone-sync-old.sh").read_text() == "earlier script" and BM.ROOT_RCLONE_CONFIG.read_text() == "earlier copy"
    assert any(NEW in n for n in BM.root_job_files(state))
    # ⏸ pausing it works all the same, and says root's copy is the earlier one
    ok, msg = BM.apply_sync_job(state, {**job, "paused": True}, job)
    assert ok and "wasn't renewed" in msg and NEW in msg and BM.ROOT_RCLONE_CONFIG.read_text() == "earlier copy"
    # allowed: root's copy is made, and what you said is kept by root
    found = BM.root_rclone_new([("sync", job)])
    assert found == [("your rclone config", "nas", NEW, "1")]
    BM.ROOT_RCLONE_OK.add(BM.rclone_setting_id(*found[0][1:]))
    assert BM.install_root_rclone_config() == (True, "")
    assert NEW in BM.ROOT_RCLONE_CONFIG.read_text() and BM.rclone_setting_id("nas", NEW, "1") in getattr(BM, APPROVED).read_text()
    assert BM.root_rclone_new([("sync", job), ("sync", {**job, "tool": "rsync"})]) == []


async def until(pilot, true):
    for _ in range(100):
        if true():
            return
        await pilot.pause(0.05)


async def asked(app, pilot):
    """The "I agree" window, once it's there (a window of the app's start can come over it on a slow computer)."""
    for _ in range(100):
        await pilot.pause(0.05)
        if isinstance(app.screen, BM.AgreeModal):
            return app.screen
        if any(isinstance(x, BM.AgreeModal) for x in app.screen_stack):
            app.pop_screen()
    raise AssertionError(f"not asked: {app.screen_stack}")


def test_allow_this_one_too(tmp_path, monkeypatch):
    """The window shows the exact setting, nothing in it styled or hidden; only a typed yes lets it go to root."""
    _state, job = root_sync(tmp_path, monkeypatch, conf("type = sftp", f"{NEW} = [red]x[/red]"))

    async def run():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            await close_popups(app, pilot)
            app.state["syncs"] = [job]
            app.state["backrest_jobs"] = []      # (a plan another test saved, with a root command not agreed to, was asked about too: 2026-12-25)
            went, said = [], []
            monkeypatch.setattr(BM, "log_activity", lambda *a, **k: said.append(a))
            app._root_commands_first(True, lambda: went.append(len(BM.ROOT_RCLONE_OK)))
            box = await asked(app, pilot)
            assert not went
            assert f"[nas] {NEW} = [red]x[/red]" in str(box.query_one("#agree-body Label").render()).replace("\u2060", "")
            assert "Allow This One Too" in str(box.query_one("#agree-ok").label)
            box.dismiss(False)             # (no: the rest is written all the same, and that job says why it isn't)
            await until(pilot, lambda: went)
            assert went == [0]
            app._root_commands_first(True, lambda: went.append(len(BM.ROOT_RCLONE_OK)))
            box = await asked(app, pilot)
            assert box.query_one("#agree-ok").disabled
            box.query_one("#agree-input").value = "I agree"
            await until(pilot, lambda: not box.query_one("#agree-ok").disabled)
            box.query_one("#agree-ok").press()
            await until(pilot, lambda: len(went) == 2)
            assert went == [0, 1] and NEW in str(said) and "[red]" not in str(said)
            app._root_commands_first(True, lambda: went.append("again"))      # (never a second question)
            assert went[-1] == "again"
            BM.ROOT_RCLONE_OK.clear()
            app._root_commands_first(False, lambda: went.append("no sudo"))      # (root's files aren't written now: nothing to ask)
            assert went[-1] == "no sudo"
    asyncio.run(run())


def test_a_plan_thats_imported_is_asked_about_too(tmp_path):
    """What the importer hands over has no name yet (a view, not a saved plan)."""
    cf = tmp_path / "backrest.conf"
    cf.write_bytes(conf("type = sftp", f"{NEW} = 1"))
    view = {"plan_id": "p", "rclone_conf": str(cf), "env": {"RCLONE_CONFIG_X_ODD": "2"}}
    assert [x[1:] for x in BM.root_rclone_new([("backrest", view)])] == [("nas", NEW, "1"), ("", "RCLONE_CONFIG_X_ODD", "2")]


# ---------- root's copies of the files a config names ----------
def test_root_gets_its_own_copy_however_the_path_is_written(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    key = tmp_path / "id"
    key.write_text("KEY")
    for name in ("key_file", "known_hosts_file", "client_certificate_path", "override.key_file", "global.ca_cert"):
        for val in [*quoted(str(key)), "~/id", "`~/id`", "$HOME/id", "${HOME}/id"]:
            data = conf("# mine", "type = sftp", f"{name}: {val}", "pass = \u00e9".encode().decode(), "host = h")
            out, extra = BM.root_rclone_conf_copy(data, tmp_path / "root", "t")
            assert [d for d, _p in extra] == [b"KEY"], (name, val)
            got = {k: v for _n, _r, k, v, _l in BM.rclone_conf_read(out.decode())}
            assert got == {"type": "sftp", name: str(extra[0][1]), "pass": "\u00e9", "host": "h"} and out.startswith(b"[nas]\n# mine\n"), out
    # a path that isn't whole can't be copied: said, never left for root to find from /
    assert "full path" in BM.root_conf_problem(conf("type = sftp", f"key_file = {str(key)[1:]}"))
    # no name in a config writes outside root's folder; bytes that aren't text stay as they are
    out, extra = BM.root_rclone_conf_copy(b"[n]\n`../../x_file` = " + str(key).encode() + b"\npass = \xff\n", tmp_path / "root", "t")
    assert extra[0][1].parent == tmp_path / "root" and b"pass = \xff\n" in out


# ---------- a plan's environment and its script's own variables ----------
def scripts_names(text):
    return set(re.findall(r"(?:^|[;&|({]\s*|\bdo |\bthen |\belse )\s*([A-Z][A-Z0-9_]*)=", text, re.M))


def test_a_plans_environment_never_runs_inside_its_script(tmp_path):
    """D='a[$(…)]' ran its command: the script counted destinations in a variable of that name. A merged plan, its settings loaded for real."""
    ran = tmp_path / "ran"
    secret = tmp_path / "secrets"
    secret.mkdir()
    job = plan_of("one", uri=str(tmp_path / "r1"), merged_plans=[plan_of("two", uri=str(tmp_path / "r2"))])
    text = BM.br_script(job).replace(str(BM.BR_SECRET_DIR), str(secret))
    names = ("D", "BM_D_", "I", "N", "P", "S", "K")
    for n in ("one", "two"):      # (as an older version wrote it: nothing left out)
        (secret / f"{n}.env").write_text("".join(f"{k}='a[$(touch {ran})]'\n" for k in names))
    loop = text[[m.start() for m in re.finditer(r"^for (BM_)?D in ", text, re.M)][0]:]
    loop = loop[:loop.index('if [ "$ON" != 1')]
    prune = text[text.index("  --prune)"):]
    prune = prune[prune.index("for "):prune.index("exit $PRC")]
    head = text[text.index("use_dest() {"):text.index("\n}\n", text.index("use_dest() {")) + 3]
    for part in (loop + "\n) ; done", prune):
        s = tmp_path / "s.sh"
        s.write_text("bm_sftp_ka() { false; }; repo_show() { echo r; }; restic() { :; }; NDEST=2; PRC=0; DS='0 1'; RES=/dev/null; RESD=/dev/null\n" + head + "\n" + part + "\n")
        r = subprocess.run(["bash", str(s)], capture_output=True, text=True, timeout=60)
        assert "destination 2" in r.stdout and not ran.exists(), r.stdout + r.stderr


def test_names_a_plans_scripts_use_are_left_out_of_its_environment():
    job = plan_of("one", check={"enabled": True, "percent": 5}, merged_plans=[plan_of("two")])
    check = BM.check_script("backrest", job, BM.load_state())
    # (arrays and paths the check sets before the settings are loaded, and uses after: RL='-orclone.program=…' reached restic as an option)
    before = scripts_names(check[:check.index("BM_ENV_SET=''")])
    used = {n for n in before if re.search(r"\$\{?#?" + n + r"\b", check[check.index("BM_ENV_SET=''"):])}
    assert "RL" in used and {n for n in used if not BM.BR_ENV_SKIP_RE.match(n)} == set()
    for n in ("AWS_ACCESS_KEY_ID", "B2_ACCOUNT_ID", "TMPDIR", "RCLONE_CONFIG_NAS_TYPE", "RESTIC_COMPRESSION"):
        assert not BM.BR_ENV_SKIP_RE.match(n)


def test_saving_a_root_sync_asks_first(tmp_path, monkeypatch):
    """Declined: nothing is saved. Allowed: it's saved, and root's copy is made with what you allowed."""
    root_sync(tmp_path, monkeypatch, conf("type = sftp", f"{NEW} = 1"))
    saved = []
    monkeypatch.setattr(BM, "apply_sync_job", lambda st, job, old=None: (saved.append((job["id"], BM.install_root_rclone_config()[0])), (True, "ok"))[1])
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}")

    async def run():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            await close_popups(app, pilot)
            app._prime_sudo = lambda: True
            app.state["syncs"] = []
            res = {"label": "job", "source": "/srv/a", "dest": "/mnt/b", "dests": ["/mnt/b"], "mode": "copy", "tool": "rclone", "trigger": "cron-root",
                   "schedule": "0 3 * * *", "create_marker": False, "_gap_ok": True, "_shared_ok": True, "_root_ok": True, "_cmp_ok": True,
                   "_previewed": True, "_unsafe_ok": True, "_root_read_ok": True}
            for yes in (False, True):
                app._save_sync_job(dict(res), None)
                (await asked(app, pilot)).dismiss(yes)
                for _ in range(40):
                    await pilot.pause(0.1)
                    if saved:
                        break
                    if not yes and _ > 5:
                        break
                assert bool(saved) == yes == bool(app.state["syncs"])
            assert saved == [(app.state["syncs"][0]["id"], True)]
            app.state["syncs"] = []
    asyncio.run(run())


def test_switching_a_plan_to_your_config_looks_first(tmp_path, monkeypatch):
    """An imported plan taken over to your own rclone config: one root can't use yet leaves the plan, and your config, as they were."""
    theirs, mine = tmp_path / "backrest.conf", tmp_path / "rclone.conf"
    monkeypatch.setattr(BM, "rclone_config_path", lambda: mine)
    for a, b in ((conf("type = sftp", "host = h"), conf("type = sftp", f"{NEW} = 1", name="other")),
                 (conf("type = sftp", f"{NEW} = 1"), conf("type = b2", name="other"))):
        theirs.write_bytes(a)
        mine.write_bytes(b)
        job = plan_of("p", uri="rclone:nas:repo", rclone_conf=str(theirs))
        before = dict(job)
        ok, why = BM.br_adopt_user_conf(job)
        assert not ok and NEW in why and job == before and mine.read_bytes() == b
    theirs.write_bytes(conf("type = sftp", "host = h"))
    assert BM.br_adopt_user_conf(job)[0] and job["rclone_conf"] == str(mine)


# ---------- the second look ----------
def test_a_remotes_own_speed_lines_are_no_question():
    """"override." sets rclone's own options for one remote, like "global." does for all."""
    for k in ("transfers", "checkers", "bwlimit", "timeout"):
        for pre in ("global", "override"):
            assert BM.root_conf_check(conf("type = sftp", f"{pre}.{k} = 4")) == (None, []), (pre, k)
    assert "program" in BM.root_conf_problem(conf("type = sftp", "override.metadata_mapper = /x"))
    assert BM.root_conf_check(conf("type = sftp", "override.log_file = /etc/x"))[1]


def test_a_refused_plan_changes_nothing_root_has(tmp_path, monkeypatch):
    """The plan's password, its settings and a merged plan's own check were already replaced or gone when its rclone config was refused."""
    cf = tmp_path / "rclone.conf"
    cf.write_bytes(conf("type = sftp", f"{NEW} = 1"))
    did = []
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda data, dest, mode, **k: (did.append(str(dest)), (True, ""))[1])
    monkeypatch.setattr(BM, "_sudo_install_file", lambda text, dest, mode, **k: (did.append(str(dest)), (True, ""))[1])
    monkeypatch.setattr(BM, "br_remove_side_units", lambda d: did.append("side units of " + d["name"]))
    monkeypatch.setattr(BM, "keep_password_copy", lambda *a, **k: ("", ""))      # (its own tests: test_round9_password.py)
    job = plan_of("one", uri="rclone:nas:r", rclone_conf=str(cf), env={"A": "new"}, schedule="", merged_plans=[plan_of("two")])
    ok, why = BM._install_br_job(job, "pw")
    assert not ok and NEW in why and did == []
    cf.write_bytes(conf("type = sftp"))
    ok, why = BM._install_br_job(job, "pw")
    assert ok, why
    assert "side units of two" in did and any(x.endswith("one.env") for x in did)


def test_a_remote_renamed_on_the_way_keeps_your_yes(tmp_path, monkeypatch):
    theirs, mine = tmp_path / "backrest.conf", tmp_path / "rclone.conf"
    monkeypatch.setattr(BM, "rclone_config_path", lambda: mine)
    theirs.write_bytes(conf("type = sftp", f"{NEW} = 1"))
    mine.write_bytes(conf("type = b2"))
    BM.ROOT_RCLONE_OK.add(BM.rclone_setting_id("nas", NEW, "1"))
    job = plan_of("p", uri="rclone:nas:repo", rclone_conf=str(theirs))
    ok, why = BM.br_adopt_user_conf(job)
    assert ok and job["uri"] == "rclone:nas-backrest:repo", why
    assert BM.root_conf_problem(mine.read_bytes()) is None


def test_switching_and_putting_back_ask_where_the_doctor_cant(tmp_path, monkeypatch):
    """Your own config isn't used by any root job yet, and a deleted job is in no list: "Rewrite All Job Files" never asked about either."""
    _state, sync = root_sync(tmp_path, monkeypatch, conf("type = sftp", f"{NEW} = 1", name="mine"))
    theirs = tmp_path / "backrest.conf"
    theirs.write_bytes(conf("type = sftp"))
    plan = plan_of("p", uri="rclone:nas:repo", rclone_conf=str(theirs))

    async def run():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            await close_popups(app, pilot)
            app._prime_sudo = lambda: True
            went = []
            app._br_switch_confs_start = lambda jobs: went.append(len(BM.ROOT_RCLONE_OK))
            app._br_switch_confs([plan])
            (await asked(app, pilot)).dismiss(False)
            await pilot.pause(0.3)
            assert not went and plan["rclone_conf"] == str(theirs)
            app._br_switch_confs([plan])
            (await asked(app, pilot)).dismiss(True)
            await until(pilot, lambda: went)
            assert went == [1]
            # ♻ a deleted root sync
            BM.ROOT_RCLONE_OK.clear()
            back = []
            monkeypatch.setattr(BM, "trash_restore", lambda m, st, ok=False: (back.append(len(BM.ROOT_RCLONE_OK)), (True, []))[1])
            app._trash_selected = lambda: {"kind": "sync", "entry": sync, "files": [], "units": [], "dir": str(tmp_path), "label": "x"}
            steps = []
            monkeypatch.setattr(app, "_confirm", lambda title, text, ok, go, *a, **k: steps.append((title, go, k)))
            app._handle_trash_button("btn-trash-restore")
            steps[0][1]()
            assert "rclone" in steps[1][0] and not back
            steps[1][1]()
            assert back == [1]
    asyncio.run(run())
