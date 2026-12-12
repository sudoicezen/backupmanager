def run_self_test() -> int:
    """Start the app invisibly, open every page, menu and Actions list, and report anything that breaks.
    Changes nothing: no job is run and nothing is saved."""
    import asyncio as _aio
    problems: list[str] = []
    visited = 0

    async def main() -> None:
        nonlocal visited
        global save_state
        real_save = save_state
        save_state = lambda *_a, **_k: None   # never write state during the test
        app = BackupManagerApp()
        app._prime_sudo = lambda: False   # (never asks for sudo: a page that would, just doesn't get root here)
        try:
            async with app.run_test(size=(180, 55)) as pilot:
                await pilot.pause(1.0)
                for _cat, tools in CATEGORY_UTILITIES.items():
                    for label, vid in tools:
                        try:
                            app._switch_to_view(vid)
                            await pilot.pause(0.3)
                            visited += 1
                        except Exception as e:
                            problems.append(f"page {label}: {type(e).__name__}: {e}")
                try:
                    app.push_screen(NavMenuModal(app.current_view or "view-home"))
                    await pilot.pause(0.3)
                    app.pop_screen()
                except Exception as e:
                    problems.append(f"main menu: {type(e).__name__}: {e}")
                for pid in list(getattr(app, "action_menus", {})):
                    try:
                        app._switch_to_view(pid)
                        await pilot.pause(0.2)
                        app._open_actions_menu(pid)
                        await pilot.pause(0.2)
                        while len(app.screen_stack) > 1:
                            app.pop_screen()
                    except Exception as e:
                        problems.append(f"≡ Actions on {pid}: {type(e).__name__}: {e}")
                await pilot.pause(0.5)
        except Exception as e:
            problems.append(f"app: {type(e).__name__}: {e}")
        finally:
            save_state = real_save

    try:
        _aio.run(main())
    except Exception as e:
        problems.append(f"could not start: {type(e).__name__}: {e}")
    print(f"backupmanager {APP_VERSION} self-test: {visited} page(s) opened.")
    if problems:
        print(f"❌ {len(problems)} problem(s):")
        for pr in problems:
            print("  - " + pr)
        return 1
    print("✅ No problems found (stylesheet, pages, main menu, Actions menus).")
    return 0


if __name__ == "__main__":
    if "--lab" in sys.argv[1:] or Path(sys.argv[0]).name.startswith("backupmanager-lab"):
        _ok, _why = lab_env_ok()
        if not _ok:
            print(f"🧪 backupmanager-lab refuses to start: {_why}.\n\nThe practice-lab version only runs inside the "
                  "lab's throw-away virtual machines, so its exercises (formatting disks, making pools, wiping "
                  "machines) can never reach a real computer.\nTo build the lab: run backupmanager normally and "
                  "open 🧪 Practice Lab.", file=sys.stderr)
            sys.exit(2)
        _ok, _why = load_namespace_module("vmlab")
        if not _ok:
            print(f"🧪 backupmanager-lab needs its module next to it ({_why}). 🖥 Open lab-main on your computer copies "
                  "it over (into ~/modules/).", file=sys.stderr)
            sys.exit(2)
        LAB_MODE = True
        _st = load_state()
        _st["plugins_enabled"] = sorted(set(_st.get("plugins_enabled") or []) | {
            "rclone", "restic", "borg", "ssh", "zfs", "btrfs", "disks", "docker"})
        save_state(_st)
        refresh_hidden_views(_st)
    # Built modules that are turned on (or that a command below needs) load now, before any page is made
    _ns_also = (tuple(m for m, i in MODULE_INDEX.items() if i.get("kind") == "namespace") if DEMO else
                ("vmlab",) if any(a.startswith("--dr-") for a in sys.argv[1:]) else ())
    for _p in load_namespace_modules(load_state(), _ns_also):
        print(f"⚠️ {_p}", file=sys.stderr)
    if DEMO:
        BR_LOG_DIR = HOME / "var-log-backupmanager"       # root folders: inside the demo home too
        BR_SECRET_DIR = HOME / "etc-backupmanager"
        ROOT_LIB_DIR = HOME / "usr-local-lib-backupmanager"
        OUTBOX_BASE = HOME / "var-lib-backupmanager-outbox"
        demo_seed()
        install_demo_fakes()
        if "--screenshots" in sys.argv[1:]:
            _i = sys.argv.index("--screenshots")
            _dir = Path(os.path.expanduser((sys.argv[_i + 1:] + ["backupmanager-screenshots"])[0])).absolute() \
                if len(sys.argv) > _i + 1 and not sys.argv[_i + 1].startswith("-") else Path.cwd() / "backupmanager-screenshots"
            print(f"🎬 Demo screenshots → {_dir}")
            _n = asyncio.run(_take_screenshots(_dir))
            print(f"🎬 {_n} screenshots saved (SVG — open in a browser; plus status-page.html).")
            sys.exit(0 if _n else 1)
    if "--self-test" in sys.argv[1:]:
        sys.exit(run_self_test())
    _cli = [a for a in sys.argv[1:] if a != "--bootstrapped"]
    if _cli and _cli[0] in CLI_CMDS:
        sys.exit(run_cli(_cli))
    install_plain_symbols()
    # (the Linux text console can't draw emoji, and a terminal without UTF-8 shows them as garbage: plain symbols there
    # on their own — 🎨 Theme still switches them for anyone)
    _enc = (getattr(sys.stdout, "encoding", None) or "").lower().replace("-", "")
    _ps = load_state().get("plain_symbols")    # (None: not chosen — then automatic; a choice in 🎨 Theme always wins)
    PLAIN_SYMBOLS = bool(_ps) if _ps is not None else (
        os.environ.get("BM_PLAIN") == "1" or os.environ.get("TERM") == "linux" or (bool(_enc) and "utf8" not in _enc))
    if "--watch" in sys.argv[1:]:
        _rc = run_watch()
        if WATCH_HUNG:
            # a check that's still stuck (a server sending a byte at a time) would keep Python from exiting until
            # systemd kills the run; everything is saved and sent by now, so leave without waiting for it
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(_rc)
        sys.exit(_rc)
    if "--status-web" in sys.argv[1:]:
        sys.exit(run_status_web())
    for _flag, _fn in (("--dr-stage", "dr_stage"), ("--dr-unstage", "dr_unstage"), ("--dr-report", "run_dr_report"),
                       ("--dr-auto", "run_dr_auto"), ("--dr-gateway", "run_dr_gateway")):
        if _flag in sys.argv[1:]:
            if "vmlab" not in NS_LOADED:
                print(f"❌ {_flag} needs the {MODULE_INDEX['vmlab']['title']} module: turn on 🧩 Plugins › "
                      f"{PLUGINS['rehearsal']['title']} in backupmanager first.", file=sys.stderr)
                sys.exit(2)
            _fn = globals()[_fn]
            _i = sys.argv.index(_flag)
            sys.exit(_fn(Path(os.path.abspath((sys.argv[_i + 1:] + ["."])[0]))))
    if "--ai-explain-monitor" in sys.argv[1:]:
        _st = load_state()
        _m = next((x for x in _st.get("monitors", []) if x["id"] == (sys.argv[sys.argv.index("--ai-explain-monitor") + 1:]
                                                                    + [""])[0]), None)
        if _m:
            ai_auto_explain(_st, f"{_m['name']} is down", ai_monitor_context(_m))
        sys.exit(0)
    if "--deliver-outbox" in sys.argv[1:]:   # the outbox service (runs as you): send on what root's jobs reported
        deliver_outbox(load_state())
        sys.exit(0)
    if "--health-alerts" in sys.argv[1:]:
        sys.exit(run_health_alerts())
    if "--restore-drill" in sys.argv[1:]:
        _i = sys.argv.index("--restore-drill")
        _a = sys.argv[_i + 1:] + ["", ""]
        sys.exit(run_restore_drill(_a[0], _a[1]))
    if "--notify" in sys.argv[1:]:
        _i = sys.argv.index("--notify")
        # text cut in the middle of a character (cut / head count bytes) must not make the alert fail
        _a = [x.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
              for x in sys.argv[_i + 1:]] + ["", "", "", "", ""]
        _st = load_state()
        _ok = _a[1] == str(COLOR_OK)
        # Discord already got it from the script itself (BM_DISCORD=1: a script that doesn't send there itself —
        # root's drills and replication); send to the other channels
        _rep: dict = {"sent": 0}
        _done = os.environ.get("BM_ALERTS_SENT") == "1"   # (bm-alert.py sent them and did the check-in already)
        if os.environ.get("BM_EXTRAS") != "0" and not _done:   # the job may send to Discord only
            _hook = None
            if os.environ.get("BM_DISCORD") == "1":   # (sent here: the message types ticked for Discord apply)
                _lv = notify_cfg(_st).get("discord_levels")
                _kind = _color_level(int(_a[1]) if _a[1].isdigit() else 15158332)
                _hook = default_webhook(_st) if (_kind in (["error", "warning", "success"] if _lv is None else _lv)
                                                 or os.environ.get("BM_FORCE") == "1") else ""
            send_notifications(_st, _a[0], _a[2], ok=_ok, discord=os.environ.get("BM_DISCORD") == "1",
                               is_success_event=_ok and os.environ.get("BM_FORCE") != "1", source=_a[3],
                               detail=_a[4], report=_rep, webhook=_hook)
        # BM_NOTIFY_STRICT=1: the caller wants to know whether the alert reached anyone (exit 3 = it didn't) —
        # decided now: nothing below (extras that may fail) can change that answer
        _rc = 3 if os.environ.get("BM_NOTIFY_STRICT") == "1" and not _rep["sent"] and not _done else 0
        with contextlib.suppress(Exception):
            if os.environ.get("BM_CHECKIN") != "0" and not _done:
                checkin_send("ok" if _ok else "fail" if _a[1] == "15158332" else "", _a[3],
                             re.sub(r" on \S+$", "", _a[4]))
        with contextlib.suppress(Exception):
            write_prom_metrics(_st)
        with contextlib.suppress(Exception):
            anomaly_alerts(_st)
        # a failed backup job: the AI may explain it (not for alerts that aren't about one job — disk health…)
        if _a[1] == "15158332" and _a[3] not in ("Disk health", "Replication", "Uptime Monitor"):
            with contextlib.suppress(Exception):
                _hit = find_job_by_detail(_st, f"{_a[0]} {_a[4]}")
                if _hit:
                    ai_auto_explain(_st, _hit[1].get("plan_id") or _hit[1]["name"], ai_job_context(*_hit))
        sys.exit(_rc)
    if "--run-config-backup" in sys.argv[1:]:
        _i = sys.argv.index("--run-config-backup")
        sys.exit(run_scheduled_config_backup(sys.argv[_i + 1] if len(sys.argv) > _i + 1 else ""))
    if RCLONE_PASS_FILE.exists() and not os.environ.get("RCLONE_CONFIG_PASS"):
        # (an encrypted rclone config with its password stored: this app's own rclone calls can open it too)
        with contextlib.suppress(OSError):
            os.environ["RCLONE_CONFIG_PASS"] = RCLONE_PASS_FILE.read_text()
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        # (no terminal — a timer, a script, a mistyped option in one: the screen app would wait forever for keys.
        # Textual draws on stderr: `backupmanager | tee log` still works)
        _odd = [a for a in sys.argv[1:] if a.startswith("-") and a not in
                ("--bootstrapped", "--demo", "--no-plugins", "--lab")]
        print("backupmanager: " + (f"unknown option {_odd[0]} — " if _odd else "") +
              "the app itself needs a terminal (over SSH: ssh -t). Commands that run without one: backupmanager help",
              file=sys.stderr)
        sys.exit(2)
    app = BackupManagerApp()
    app.run()
    if getattr(app, "restart_after_exit", False):
        # Start the freshly installed version (through the bootstrap, in case it needs new packages).
        script = str(running_script_path())
        os.execv(sys.executable, [sys.executable, script, *[a for a in sys.argv[1:] if a != "--bootstrapped"]])
