    # ----- 📅 schedule overview -----
    def _sched_refresh(self) -> None:
        try:
            self.query_one("#sched-summary", Label).update("⏳ Reading every timer…")
        except Exception:
            return
        self._sched_worker()

    @work(thread=True, exclusive=True, group="schedule")
    def _sched_worker(self) -> None:
        items = schedule_items(self.state)
        clashes = schedule_clashes(items)
        self.call_from_thread(self._sched_show, items, clashes)

    def _sched_show(self, items: list[dict], clashes: list[dict]) -> None:
        try:
            t = self.query_one("#sched-table", DataTable)
            wk = self.query_one("#sched-week", TextArea)
        except Exception:
            return
        t.clear()
        items.sort(key=lambda i: (i["runs"][0] if i["runs"] else (0 if i.get("continuous") else 9e12)))
        for i in items:
            nxt = time.strftime("%a %d %b %H:%M", time.localtime(i["runs"][0])) if i["runs"] else \
                ("always" if i.get("continuous") else "not in the next 7 days")
            took = "—" if i.get("continuous") else (f"{i['minutes']:.0f} min" + ("" if i["measured"] else " (guess)"))
            t.add_row("⚠️" if i.get("clash") else "✅", nxt, i["what"], i["kind"], i["schedule"][:34], took,
                      (i.get("clash") or "")[:70])
        if not items:
            t.add_row("", "", "Nothing runs by itself yet", "", "", "", "")
        lines = []
        y, mon, today = time.localtime()[:3]
        starts = [time.mktime((y, mon, today + n, 0, 0, 0, 0, 0, -1)) for n in range(8)]   # (a day can be 23 or 25 hours long)
        for d0, d1 in zip(starts, starts[1:]):
            todays = sorted(((r, i) for i in items for r in i["runs"] if d0 <= r < d1), key=lambda x: x[0])
            lines.append(time.strftime("%A %d %B", time.localtime(d0)) + ("" if todays else " — nothing scheduled"))
            for r, i in todays:
                end = r + i["minutes"] * 60
                lines.append(f"   {time.strftime('%H:%M', time.localtime(r))}–{time.strftime('%H:%M', time.localtime(end))}"
                             f"  {i['what']}" + (f"   ⚠️ {i['clash']}" if i.get("clash") else ""))
        if clashes:
            lines += ["", "Clashes:"]
            for c in clashes[:30]:
                who = (f"{c['a']['what']} + {c['b']['what']}" if c.get("b") else
                       " + ".join(x["what"] for x in c.get("crowd", [])))
                lines.append(f"  ⚠️ {time.strftime('%a %H:%M', time.localtime(c['when']))}: {who} — {c['why']}")
            lines.append("  → move one of them: Edit the job and pick another time (an hour apart is usually enough).")
        wk.load_text("\n".join(lines))
        cont = sum(1 for i in items if i.get("continuous"))
        self.query_one("#sched-summary", Label).update(
            f"{len(items)} scheduled item(s){f' ({cont} running continuously)' if cont else ''} · "
            + (f"[bold]⚠️ {len(clashes)} clash(es)[/bold]" if clashes else "✅ no clashes in the next 7 days"))

    # ----- 🩺 disk health -----
    def _dh_refresh(self, prompt: bool = True) -> None:
        root = (prompt and self._prime_sudo()) or \
            subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0
        try:
            self.query_one("#dh-summary", Label).update("⏳ Reading the disks…" if root else
                                                        "🔒 SMART needs sudo — press 🔄 Refresh.")
        except Exception:
            return
        self._dh_worker(root)

    @work(thread=True, exclusive=True, group="diskhealth")
    def _dh_worker(self, root: bool) -> None:
        devs, _e = list_block_devices()
        disks = [d for d in devs if d["type"] == "disk" and not d["path"].startswith(("/dev/loop", "/dev/zram"))]
        rows = [{**smart_disk(d["path"]), "model": d["model"]} if root and shutil.which("smartctl") else
                {"dev": d["path"], "model": d["model"], "ok": None, "issues": [], "temp": "", "hours": "",
                 "note": "needs sudo" if shutil.which("smartctl") else "smartmontools isn't installed"}
                for d in disks]
        self.call_from_thread(self._dh_show, rows, scrub_targets(), disks_away())

    def _dh_show(self, rows: list[dict], scrubs: list[dict], away: list[dict] | None = None) -> None:
        # (a disk with an open warning that isn't connected: a row of its own, never counted as healthy)
        rows = rows + [{"away": a, "dev": "not connected", "model": a["name"], "ok": None, "issues": a["lines"], "temp": "", "hours": "",
                        "note": ""} for a in away or []]
        self.dh_rows, self.dh_scrubs = rows, scrubs
        try:
            t, sc = self.query_one("#dh-disks", DataTable), self.query_one("#dh-scrubs", DataTable)
        except Exception:
            return
        t.clear()
        for r in rows:
            issues = r.get("issues") or []
            flag = "❌" if r.get("ok") is False or any("FAILING" in i or "critical" in i for i in issues) else \
                ("⚠️" if issues else ("✅" if r.get("ok") else "○"))
            flag = "🔌" if r.get("away") else flag
            r["flag"] = flag
            t.add_row(flag, r["dev"], (r.get("model") or "")[:30], r.get("temp", ""), r.get("hours", ""),
                      (r.get("last_test") or "—")[:40], (f"open since it was last seen ({r['away']['seen']}): " if r.get("away") else "") +
                      ", ".join(issues) or r.get("note") or ("SMART gave no verdict" if r.get("ok") is None else "—"))
        with contextlib.suppress(Exception):
            self.query_one("#btn-dh-forget", Button).display = bool(away)
        sc.clear()
        for x in scrubs:
            sc.add_row("❌" if x["problem"] else ("✅" if x["schedule"] else "⚠️"), x["kind"], x["name"],
                       x["last"][:60], x["schedule"] or "not scheduled")
        if not scrubs:
            sc.add_row("", "", "No ZFS pools or Btrfs filesystems", "", "")
        bad = sum(r.get("flag") in ("❌", "⚠️") for r in rows)
        unread = sum(r.get("flag") == "○" for r in rows)
        unsched = sum(not x["schedule"] for x in scrubs)
        said = ([f"{bad} need attention"] if bad else []) + ([f"{unread} not checked"] if unread else []) + (
            [f"{len(away)} not connected, with an open warning"] if away else [])
        alert = run_systemctl_system_enabled(f"{DISK_HEALTH_UNIT}.timer")
        self.query_one("#dh-summary", Label).update(
            f"{len(rows) - len(away or [])} disk(s), {', '.join(said) or 'all healthy as far as SMART can tell'}"
            f" · {len(scrubs)} pool(s) / filesystem(s){', ' + str(unsched) + ' without a scrub schedule' if unsched else ''}"
            f" · daily check & alerts: {'on' if alert else 'off'}")

    def _dh_disk_menu(self) -> list:
        r = self._table_row("dh-disks", getattr(self, "dh_rows", []))
        if not r:
            return []
        if r.get("away"):
            return [("🗑 Forget this disk (it's gone for good)…", lambda: self._dh_forget(r["away"]))]

        def full() -> None:
            if self._prime_sudo():
                self._show_text(f"🩺 {r['dev']}", _run_quiet(["sudo", "-n", "smartctl", "-x", r["dev"]], timeout=60)[1])

        def test(kind: str) -> None:
            def go() -> None:
                if not self._prime_sudo():
                    return
                rc, out = _run_quiet(["sudo", "-n", "smartctl", "-t", kind, r["dev"]], timeout=60)
                m = re.search(r"Please wait (\d+) minutes", out)
                self._result(f"🧪 {r['dev']}", rc == 0, (f"The {kind} self-test is running inside the disk"
                             + (f" (about {m.group(1)} minutes)" if m else "") + ". The disk stays usable; the result "
                             "appears under 'Last self-test' afterwards.") if rc == 0 else out[-800:])
            self._confirm(f"Start a {kind} self-test?", f"{r['dev']} tests itself in the background "
                          + ("(a few minutes)." if kind == "short" else "(hours on a big disk — it reads every sector)."),
                          "Start Test", go, "primary")
        return [("📄 Full SMART report", full), ("🧪 Run a short self-test (minutes)", lambda: test("short")),
                ("🧪 Run a long self-test (reads the whole disk)", lambda: test("long"))]

    def _dh_forget_pick(self) -> None:
        """The page's button: the row it's on, else the only one, else a list."""
        rows = [r for r in getattr(self, "dh_rows", []) if r.get("away")]
        if not rows:
            self.set_status("No disk with an open warning is missing: nothing to forget.")
            return
        t = self.query_one("#dh-disks", DataTable)
        cur = self.dh_rows[t.cursor_row] if t.cursor_row is not None and 0 <= t.cursor_row < len(self.dh_rows) else {}
        one = cur if cur.get("away") else rows[0] if len(rows) == 1 else None
        if one:
            self._dh_forget(one["away"])
        else:
            self._menu_fns("🗑 Forget which disk?", [(f"{r['away']['name']} ({r['away']['serial']})",
                                                     lambda r=r: self._dh_forget(r["away"])) for r in rows])

    def _dh_forget(self, a: dict) -> None:
        def go() -> None:
            if not self._prime_sudo():
                return
            ok, err = forget_disk(a["key"])
            if ok:
                log_activity("Disk health", f"Forgot {a['name']} ({a['serial']})", "\n".join(a["lines"]))
            self._result("🗑 Forget this disk", ok, f"{a['name']} ({a['serial']}) is forgotten." if ok else err)
            self._dh_refresh(prompt=False)
        self._confirm("🗑 Forget this disk?", f"Disk: {escape_markup(a['name'])}\nSerial number: {escape_markup(a['serial'])}\nLast seen: {a['seen']}\n"
                      "Its open warning:\n" + "\n".join("  " + escape_markup(x) for x in a["lines"]) +
                      "\n\nDo this when the disk is gone for good (replaced, sold, thrown away). Only the note about it goes; nothing on any disk "
                      "changes. If it's plugged in again, it's checked like any other disk.", "Forget It", go, "primary")

    def _dh_scrub_menu(self) -> list:
        x = self._table_row("dh-scrubs", getattr(self, "dh_scrubs", []))
        if not x or not x.get("kind"):
            return []

        def now() -> None:
            def go() -> None:
                if not self._prime_sudo():
                    return
                cmd = ["zpool", "scrub", x["target"]] if x["kind"] == "zfs" else ["btrfs", "scrub", "start", x["target"]]
                rc, out = _run_quiet(["sudo", "-n", *cmd], timeout=60)
                self._result("🧽 Scrub", rc == 0, "Started — it runs in the background (hours on big pools); "
                             "everything stays usable, a bit slower." if rc == 0 else out[-800:])
                self._dh_refresh(prompt=False)
            self._confirm(f"Scrub {x['name']} now?", "Reads every block back and repairs what it can from "
                          "redundant copies. Safe to run while in use, but it keeps the disks busy for a while.",
                          "Start Scrub", go, "primary")

        def schedule() -> None:
            if not self._prime_sudo():
                return
            esc = _run_quiet(["systemd-escape", "-p", x["target"]], timeout=5)[1].strip() if x["kind"] == "btrfs" \
                else x["target"]
            ok, out = install_scrub(x["kind"], x["target"], x["name"], esc)
            self._result("🗓 Monthly scrub", ok, f"{x['name']} is scrubbed on the 1st of every month (03:00–05:00)."
                         if ok else out[-600:])
            self._dh_refresh(prompt=False)

        items = [("🧽 Scrub now", now), ("📄 Status", lambda: self._show_text(
            f"🧽 {x['name']}", _run_quiet(["zpool", "status", "-v", x["target"]] if x["kind"] == "zfs" else
                                          ["sudo", "-n", "btrfs", "scrub", "status", x["target"]], timeout=30)[1]))]
        if not x["schedule"]:
            items.insert(1, ("🗓 Scrub it every month", schedule))
        return items

    def _dh_alerts(self) -> None:
        on = run_systemctl_system_enabled(f"{DISK_HEALTH_UNIT}.timer")
        fields = [
            {"kind": "note", "value": "Once a day (as root), every disk's SMART health and key warning counters, "
                                      "ZFS pool status and Btrfs error counters are checked. An alert goes out "
                                      "when something new turns up (not again every day for the same problem). A disk "
                                      "counts as healthy again only once it was checked and passed: asleep or unplugged, "
                                      "its warning stays open."},
            {"kind": "checkbox", "id": "on", "value": True, "label": "Daily check & alerts on"
                                                                   + (" (it's on now — untick to turn it off)" if on else "")},
        ]
        if not os_alerts_go_to(self.state, {}):
            fields.append({"kind": "note", "value": "[yellow]Nothing is set up under 🔔 Notifications (Discord, ntfy, email…), so "
                                                    "nobody would be told — problems are only written to the journal."
                                                    "[/yellow]"})

        def go(v: dict | None) -> None:
            if v is None or not self._prime_sudo():
                return
            script = ROOT_LIB_DIR / f"{DISK_HEALTH_UNIT}.sh"
            if not v["on"]:
                _run_quiet(["sudo", "-n", "systemctl", "disable", "--now", f"{DISK_HEALTH_UNIT}.timer"], timeout=30)
                self._result("🔔 Disk health alerts", True, "The daily check is off.")
                self._dh_refresh(prompt=False)
                return
            ok, err = install_disk_health(self.state)
            _rc, now = _run_quiet(["sudo", "-n", str(script), "--dry-run"], timeout=120)
            self._result("🔔 Disk health alerts", ok,
                         ("Daily check on. Right now:\n\n" + now.strip()) if ok else err[-600:])
            self._dh_refresh(prompt=False)
        self.push_screen(FormModal("🔔 Daily disk health check", fields, "Save", "primary"), go)

    # ----- 🔒 ransomware protection -----
    def _ransom_refresh(self) -> None:
        try:
            self.query_one("#ransom-summary", Label).update("⏳ Checking every backup destination…")
        except Exception:
            return
        self._ransom_worker()

    @work(thread=True, exclusive=True, group="ransom")
    def _ransom_worker(self) -> None:
        rows = ransom_report(self.state)
        self.call_from_thread(self._ransom_show, rows)

    def _ransom_show(self, rows: list[dict]) -> None:
        self.ransom_rows = rows
        try:
            t = self.query_one("#ransom-table", DataTable)
        except Exception:
            return
        t.clear()
        for r in rows:
            t.add_row(r["grade"], r["job"], r["engine"], _no_login(r["repo"])[:60], r["why"][:110])
        if not rows:
            t.add_row("", "No backup jobs yet", "", "", "")
        good = sum(r["grade"] == "✅" for r in rows)
        maybe = sum(r["grade"] == "🟡" for r in rows)
        bad = sum(r["grade"] == "❌" for r in rows)
        self.query_one("#ransom-summary", Label).update(
            f"✅ {good} protected · 🟡 {maybe} depend on the server or the key · ❌ {bad} deletable from here"
            + ("   —   aim for at least one ✅ (or an offline USB copy) per important folder" if bad or maybe else ""))

    def _ransom_row_menu(self) -> list:
        r = self._table_row("ransom-table", getattr(self, "ransom_rows", []))
        if not r:
            return []
        items = [("📖 How to protect this kind of storage", lambda: self._show_text(
            "📖 Protecting backups from ransomware", RANSOM_GUIDE))]
        remote = r["repo"].startswith("ssh://") or is_ssh_location(r["repo"])
        on = r.get("why") == BORG_LOCAL_APPEND_ONLY
        # (`borg config` works only on a repository on this computer: over SSH it's the server's key line instead)
        if r["engine"] == "borg" and not remote and not on:
            items.insert(0, ("🔒 Make this Borg repository append-only…", lambda: self._borg_append_only(r)))
        if r["engine"] == "borg" and remote:
            items.insert(0, ("📋 The authorized_keys line that forces append-only on the server",
                             lambda: self._borg_ssh_line(r)))
        if r["engine"] == "borg" and not remote and on:
            items.insert(0, ("🔓 Allow deletions again (prune)…", lambda: self._borg_append_only(r, off=True)))
        return items

    def _borg_append_only(self, r: dict, off: bool = False) -> None:
        j = r["jobref"]
        pf = next((x.get("password_file", "") for x in restic_repos(j) if x["repo"] == r["repo"]), "")

        def go() -> None:
            env = {**os.environ, "BORG_PASSCOMMAND": f"cat {shlex.quote(pf)}", "BORG_RSH": "ssh -o BatchMode=yes"}
            try:
                p = subprocess.run(["borg", "config", r["repo"], "append_only", "0" if off else "1"],
                                   capture_output=True, text=True, env=env, timeout=120)
                ok, out = p.returncode == 0, (p.stderr or p.stdout).strip()
            except (OSError, subprocess.TimeoutExpired) as e:
                ok, out = False, str(e)
            if ok and not off and j.get("prune_weekly", True):
                note = ("\n\n⚠️ This job still prunes — pruning an append-only repository doesn't free space (it's "
                        "only recorded). Turn pruning off in the job, or prune from a trusted machine.")
            else:
                note = ""
            self._result("🔒 Borg append-only", ok, (("Deletions are allowed again." if off else
                                                     "The repository is append-only now: backups can be added, not "
                                                     "deleted.") + note) if ok else f"borg config failed: {out[-800:]}")
            self._ransom_refresh()
        if off:
            self._confirm("🔓 Allow deletions again?", f"{_no_login(r['repo'])} stops being append-only: this computer (and "
                          "anything that takes it over) can delete and prune its backups again.", "Allow Deletions", go)
        else:
            self._confirm("🔒 Make it append-only?", f"{_no_login(r['repo'])}: from now on backups can be added but not deleted "
                          "from here. Pruning no longer frees space (prune from a trusted machine instead).",
                          "Make Append-only", go, "warning")

    @staticmethod
    def _borg_serve_path(repo: str) -> str:
        """The folder of a repository over SSH as `borg serve` on the server has to be given it, ready for a shell.
        Borg's /./x and /~/x mean "x in the home folder", where the server's command starts; serve doesn't know them."""
        m = re.match(r"^ssh://[^/]+(/.*)$" if repo.startswith("ssh://") else r"^(?:[^@/]+@)?(?:\[[^\]]+\]|[^:/]+):(.+)$", repo, re.S)
        path = m.group(1) if m else "/path/to/repo"
        home = re.match(r"^/?~([A-Za-z0-9._-]+)(?=/|$)", path)
        if home:                                  # (another user's home: the server's shell fills in an unquoted ~name)
            rest = path[home.end():]
            return f"~{home.group(1)}" + ("/" + shlex.quote(rest.strip("/")) if rest.strip("/") else "")
        rel = re.match(r"^(?:/?~|/\.)(?:/+|$)", path)
        if rel:
            path = path[rel.end():] or "."
        return shlex.quote("./" + path if path.startswith("-") else path)

    def _borg_ssh_line(self, r: dict) -> None:
        # (in authorized_keys a " inside the command is written \")
        path = self._borg_serve_path(r["repo"]).replace('"', '\\"')
        line = (f'command="borg serve --append-only --restrict-to-path {path}",restrict '
                "ssh-ed25519 AAAA…your-backup-key… backup-key")
        self._show_text("📋 Force append-only on the server", "Put this line (with this computer's public key) in "
                        "~/.ssh/authorized_keys of the backup account on the server — replacing the plain line for "
                        "that key. The key can then only add Borg backups to that repository: no shell, no deleting.\n\n"
                        f"{line}\n\nUse a key that's only for backups (it can't log in normally any more). This "
                        "computer's keys are listed on SSH → 🔑 Hosts & Keys (📋 Copy Public Key).")

    # ----- 🛟 recovery scorecard -----
    def _palette_press(self, vid: str, bid: str) -> None:
        """A button picked in the Ctrl+P palette: open its page, then press it (even if it's in ≡ Actions)."""
        self._switch_to_view(vid)

        def press() -> None:
            try:
                b = self.query_one(f"#{bid}", Button)
            except Exception:
                return
            self._when_mounted(b, lambda: b.post_message(Button.Pressed(b)))   # (a page built just now)
        self.call_after_refresh(press)

    # ----- 🔎 Find a File in Any Backup -----
    def _ff_jobs(self, which: str, left: list[str]) -> list[dict]:
        """Search contexts for every backup job (restic, Backrest, Borg, Kopia, tar), each of its destinations. left: gets a
        line for each one that can't be searched, and why — "nothing found" mustn't be said about those."""
        out = []

        def add(what: str, make) -> None:
            try:
                out.append(make())
            except Exception as e:  # noqa: BLE001 — one job's trouble never stops the search in the others
                left.append(f"{what}: {e}")
        if which in ("all", "restic"):
            for j in self.state.get("restic_jobs", []):
                for i, r in enumerate(restic_repos(j), 1):
                    add(f"{j['name']} → {_no_login(r['repo'])}", lambda j=j, i=i: {**self._restic_ctx_for_job(j, i), "kind": "restic"})
            for j in self.state.get("backrest_jobs", []):
                for d in br_dests(j):      # a merged plan: every destination
                    add(f"{j.get('plan_id') or j['name']} → {_no_login(d['uri'])}", lambda j=j, d=d: {
                        **self._restic_ctx_for_br({**j, **d, "maps": d.get("maps") or j.get("maps") or []}), "kind": "restic"})
        for j in self.state.get("backup_jobs", []):
            eng = j.get("engine", "borg")
            if which not in ("all", eng):
                continue
            if not shutil.which(eng):
                left.append(f"{j['name']} ({eng}): {eng} isn't installed here, so its backups can't be read")
                continue
            for i, r in enumerate(restic_repos(j), 1):
                add(f"{j['name']} ({eng}) → {_no_login(r['repo'])}", lambda eng=eng, j=j, i=i: self._engine_ctx(eng, j, i))
        return out

    def _ff_search_ask(self) -> None:
        last = getattr(self, "_ff_last", {})
        fields = [
            {"kind": "input", "id": "pat", "label": "File or folder name (part of it, or wildcards: *.jpg, "
                                                    "invoice-2024*, Documents/taxes*):", "value": last.get("pat", "")},
            {"kind": "checkbox", "id": "icase", "value": last.get("icase", True), "label": "Ignore upper / lower case"},
            {"kind": "select", "id": "which", "label": "Look in:", "value": last.get("which", "all"),
             "options": [("Every backup job and snapshot", "all"), ("Restic jobs and Backrest plans", "restic"),
                         ("Borg jobs", "borg"), ("Kopia jobs", "kopia"), ("tar jobs", "tar"),
                         ("ZFS / Btrfs snapshots only", "fs")]},
            {"kind": "input", "id": "n", "label": "Borg, Kopia and tar: search the newest N backups of each job "
                                                  "(each one is read whole):", "value": str(last.get("n", 10))},
            {"kind": "note", "value": "[dim]Restic searches every snapshot at once and is quick. Remote Borg / tar "
                                      "backups are downloaded to be read — keep N small for those.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            if not v["pat"].strip():
                return "Type what to look for."
            if not v["n"].strip().isdecimal() or int(v["n"]) < 1:
                return "N must be 1 or more."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            self._ff_last = {"pat": v["pat"].strip(), "icase": bool(v["icase"]), "which": v["which"], "n": int(v["n"])}
            left: list[str] = []
            ctxs = [] if v["which"] == "fs" else self._ff_jobs(v["which"], left)
            if any(c.get("sudo") for c in ctxs) and not self._prime_sudo():
                left += [f"{c.get('label', c.get('name'))}: only root can read it, and sudo wasn't allowed" for c in ctxs if c.get("sudo")]
                ctxs = [c for c in ctxs if not c.get("sudo")]
            if getattr(self, "_ff_cancel", None) is not None:
                self._ff_cancel.set()     # (a search still going on stops: its results took the place of the new one's)
            self._ff_cancel = threading.Event()
            self._ff_rows, self._ff_filter = [], ""
            self._ff_show()
            self._ff_worker(ctxs, dict(self._ff_last), v["which"] in ("all", "fs"), self._ff_cancel, left)
        self.push_screen(FormModal("🔎 Find a file in any backup", fields, "Search", "primary", validate), go)

    @work(thread=True, exclusive=True, group="findfile")
    def _ff_worker(self, ctxs: list[dict], q: dict, fs: bool, cancel: threading.Event, left: list[str]) -> None:
        rows, errs = [], list(left)

        def show(fn, *a) -> None:       # (only while this is still the search on the page)
            self.call_from_thread(lambda: fn(*a) if self._ff_cancel is cancel else None)
        total = len(ctxs) + (1 if fs else 0)
        for i, ctx in enumerate(ctxs, 1):
            if cancel.is_set():
                break
            show(self._ff_status, f"🔎 {i}/{total}: {ctx.get('label', ctx.get('name'))}… ({len(rows)} found so far)")
            try:
                found, err = search_backup(ctx, q["pat"], q["icase"], q["n"], cancel)
            except Exception as e:  # noqa: BLE001
                found, err = [], str(e)
            rows += [(ctx, m) for m in found]
            if err:
                errs.append(f"{ctx.get('label', ctx.get('name'))}: {err}")
            show(self._ff_set_rows, list(rows))
        if fs and not cancel.is_set():
            show(self._ff_status, f"🔎 {total}/{total}: ZFS / Btrfs snapshots…")
            unread: list[str] = []
            try:
                rows += [({"kind": "fs", "label": m["snap"]["short_id"], "name": "snapshot"}, m)
                         for m in search_fs_snapshots(q["pat"], q["icase"], cancel, deadline=time.time() + 300, unread=unread,
                                                       jobs=self.state.get("snapshot_jobs"))]
            except Exception as e:  # noqa: BLE001
                errs.append(f"snapshots: {e}")
            errs += [f"snapshots: {x}" for x in unread]
        show(self._ff_done, rows, errs, cancel.is_set())

    def _ff_status(self, text: str) -> None:
        try:
            self.query_one("#ff-summary", Label).update(text)
        except Exception:
            pass

    def _ff_set_rows(self, rows: list) -> None:
        self._ff_rows = rows
        self._ff_show()

    def _ff_done(self, rows: list, errs: list, stopped: bool) -> None:
        self._ff_rows = rows
        self._ff_show()
        files = len({m["path"] for _c, m in rows})
        self._ff_status((f"⏹ Stopped. " if stopped else "") +
                        (f"Found {files} file(s) / folder(s) in {len(rows)} version(s). Enter on one to restore it "
                         "or see its other versions." if rows else
                         f"⚠️ {len(errs)} place(s) couldn't be searched, or not to the end — the file may be in one of them. "
                         "Nothing found in the rest." if errs else "Nothing found — try fewer letters (part of the "
                         "name is enough), or browse a backup by date: Enter on the job › 📸 Snapshots.") +
                        (f"  ⚠️ {len(errs)} place(s) couldn't be searched, or not to the end (Enter on a result › 🔍 Problems)."
                         if errs and rows else ""))
        self._ff_errs = errs
        if errs and not rows:
            self._show_text("🔎 Couldn't search everywhere", "\n".join(errs))

    def _ff_show(self) -> None:
        try:
            t = self.query_one("#ff-table", DataTable)
        except Exception:
            return
        flt = getattr(self, "_ff_filter", "")
        rows = [r for r in getattr(self, "_ff_rows", []) if not flt or r[1]["path"] == flt]
        rows.sort(key=lambda r: (r[1]["path"], r[1]["snap"].get("time", "")), reverse=False)
        # newest version first within each path
        grouped: dict[str, list] = {}
        for r in rows:
            grouped.setdefault(r[1]["path"], []).append(r)
        ordered = [x for p in sorted(grouped) for x in sorted(grouped[p], key=lambda r: r[1]["snap"].get("time", ""),
                                                                 reverse=True)]
        self._ff_view = ordered
        t.clear()
        for ctx, m in ordered[:3000]:
            t.add_row(("📁 " if m["type"] == "dir" else "📄 ") + os.path.basename(m["path"].rstrip("/"))[:50],
                      m["snap"].get("time", "")[:16].replace("T", " "), human_size(m["size"]) if m["size"] else "",
                      m.get("mtime", ""), (ctx.get("name") or ctx.get("label", ""))[:28] + f" ({ctx.get('kind')})",
                      os.path.dirname(m["path"].rstrip("/"))[:80])
        if not ordered:
            t.add_row("", "", "", "", "", "🔎 Search… finds every version of a file in all your backups")

    def _ff_row_menu(self) -> list:
        r = self._table_row("ff-table", getattr(self, "_ff_view", []))
        if not r:
            return []
        ctx, m = r
        is_dir = m["type"] == "dir"
        n = sum(1 for _c, x in getattr(self, "_ff_rows", []) if x["path"] == m["path"])
        items = [("↩ Restore this version…", lambda: self._ff_restore(ctx, m))]
        if getattr(self, "_ff_filter", ""):
            items.append(("📋 Show every result again", lambda: (setattr(self, "_ff_filter", ""), self._ff_show())))
        elif n > 1:
            items.append((f"🕘 Show only this {'folder' if is_dir else 'file'}'s {n} versions",
                          lambda: (setattr(self, "_ff_filter", m["path"]), self._ff_show())))
        if getattr(self, "_ff_errs", []):
            items.append(("🔍 Problems while searching", lambda: self._show_text("🔎 Problems", "\n".join(self._ff_errs))))
        return items

    def _ff_restore(self, ctx: dict, m: dict) -> None:
        if ctx.get("kind") != "fs":
            if ctx.get("sudo") and not self._prime_sudo():
                return
            self._snapshot_restore(ctx, m["snap"], m["path"], m["type"] == "dir")
            return
        stamp = m["snap"].get("time", "").replace(":", "").replace("T", "-")[:15]
        fields = [
            {"kind": "note", "value": f"Copy [bold]{m['path']}[/bold] back from {m['snap']['short_id']} "
                                      f"({m['snap'].get('time', '').replace('T', ' ')})."},
            {"kind": "select", "id": "where", "label": "Restore to:", "value": "folder",
             "options": [("📁 A separate folder (safe — nothing existing is touched)", "folder"),
                         ("↩️ The original location (replaces what's there now)", "original")]},
            {"kind": "input", "browse": "folder", "id": "target", "label": "Folder:", "value": str(HOME / f"restore-snapshot-{stamp}")},
        ]

        def validate(v: dict) -> str | None:
            if v["where"] == "folder" and not os.path.isabs(os.path.expanduser(v["target"].strip())):
                return "Type the folder as a full path (starting with / or ~)."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            dest = m["path"] if v["where"] == "original" else \
                os.path.join(os.path.expanduser(v["target"].strip()), os.path.basename(m["path"].rstrip("/")))

            def work(root: bool) -> tuple[int, str]:
                sudo = ["sudo", "-n"] if root else []
                if v["where"] != "original":      # (with mkdir, as root when needed: a folder you can't write in ended the app)
                    rc, out = _run_quiet(sudo + ["mkdir", "-p", "--", os.path.dirname(dest)], timeout=60)
                    if rc != 0:
                        return rc, f"The folder {os.path.dirname(dest)} can't be made: {out.strip()[-200:]}. Nothing was copied — pick another folder."
                # (as root: never through a link. One on the way there stops it, one in a file's place is replaced by the file, and
                # one in a folder's place cp refuses by itself)
                odd = links_on_the_way(dest) if root and v["where"] == "original" else []
                if odd:
                    return 1, f"{'; '.join(odd)}. Root doesn't write through a link: restore into a separate folder, and copy from there."
                if v["where"] == "original" and not os.path.isdir(os.path.dirname(dest)):
                    # (its whole folder was deleted too: made again first — cp can't, and this is when the file is needed most)
                    rc, out = _run_quiet(sudo + ["mkdir", "-p", "--", os.path.dirname(dest)], timeout=60)
                    if rc != 0:
                        return rc, f"Its folder {os.path.dirname(dest)} is gone and can't be made again: {out.strip()[-200:]}. Nothing was copied."
                rc, out = _run_quiet(sudo + ["cp", "-a", *(["--remove-destination"] if root else []), *(["-T"] if m["type"] == "dir" else []),
                                             "--", m["src"], dest], timeout=3600)
                unsafe = on_disk_problem(dest, root) if rc == 0 else ""
                return (1, f"Copied to {dest}, but {unsafe}. A power cut now would damage it: check that disk, then restore again.") if unsafe else (rc, out)

            def copy(root: bool = False) -> None:
                def done(res: tuple[int, str]) -> None:
                    rc, out = res
                    if rc != 0 and not root and ("denied" in out.lower() or "not permitted" in out.lower()) and self._prime_sudo():
                        copy(True)
                        return
                    log_activity("Restore", f"Restored {m['path']} from {m['snap']['short_id']}" + ("" if rc == 0 else
                                                                                                   " (failed)"), dest)
                    self.set_status("✅ Restored." if rc == 0 else "❌ The restore didn't go through.")
                    self._result("↩ Restore", rc == 0, f"Copied to {dest}." if rc == 0 else out.strip()[-400:])
                    if rc == 0 and v["where"] == "original":
                        self._markers_after_restore([dest])
                self._in_background(lambda: work(root), done, f"⏳ Copying {m['path']} back…")
            if os.path.lexists(dest):
                self._confirm("Replace what's there now?",
                              f"{dest} already exists. The copy from the snapshot replaces it"
                              + (" (files in it that aren't in the snapshot are kept)." if m["type"] == "dir" else "."),
                              "Replace", copy, footer="Snapshots aren't changed, so you can restore again later.")
            else:
                copy()
        self.push_screen(FormModal("↩ Restore from a snapshot", fields, "Restore", "success", validate), go)

    # ----- 🧹 Exclude Advisor -----
    def _ex_jobs(self) -> list[tuple[str, dict]]:
        return [("restic", j) for j in self.state.get("restic_jobs", [])] + \
            [(j.get("engine", "borg"), j) for j in self.state.get("backup_jobs", [])]

    def _ex_scan(self, only: str = "") -> None:
        self._ex_cancel = threading.Event()
        jobs = [x for x in self._ex_jobs() if not only or f"{x[0]}:{x[1]['name']}" == only]
        if not hasattr(self, "_ex_res"):
            self._ex_res = {}
        self._ex_worker(jobs)

    @work(thread=True, exclusive=True, group="exclude-advisor")
    def _ex_worker(self, jobs: list) -> None:
        for i, (kind, job) in enumerate(jobs, 1):
            if self._ex_cancel.is_set():
                break
            job = current_job(self.state, kind, job)     # (as it is now: it may have been saved anew, or removed)
            if job is None:
                continue
            self.call_from_thread(self._ex_status, f"🔍 {i}/{len(jobs)}: looking through {kind} job "
                                                   f"'{job['name']}' (up to a minute)…")
            try:
                res = exclude_advice(kind, job, self.state, 60, self._ex_cancel)
            except Exception as e:  # noqa: BLE001
                res = {"items": [], "overlaps": [], "partial": True, "error": str(e)}
            self._ex_res[f"{kind}:{job['name']}"] = res
            self.call_from_thread(self._ex_show)
        self.call_from_thread(self._ex_show, True)

    def _ex_status(self, text: str) -> None:
        try:
            self.query_one("#ex-summary", Label).update(text)
        except Exception:
            pass

    def _ex_show(self, done: bool = False) -> None:
        try:
            t = self.query_one("#ex-table", DataTable)
        except Exception:
            return
        res = getattr(self, "_ex_res", {})
        self._ex_rows = []
        t.clear()
        total = 0
        for kind, job in self._ex_jobs():
            r = res.get(f"{kind}:{job['name']}")
            self._ex_rows.append((kind, job, r))
            if r is None:
                t.add_row(job["name"], kind, ", ".join(job_sources(job))[:50], "not scanned", "", "")
                continue
            save = sum(x["size"] for x in r["items"])
            total += save
            t.add_row(job["name"], kind, ", ".join(job_sources(job))[:50],
                      (human_size(save) if save else "—") + (" +" if r.get("partial") else ""),
                      str(len(r["items"])) if r["items"] else "✅ none",
                      ("⚠️ " + "; ".join(r["overlaps"])[:70]) if r["overlaps"] else "—")
        if not self._ex_rows:
            t.add_row("No backup jobs yet", "", "", "", "", "")
        if done or res:
            self._ex_status(f"Could save about {human_size(total)} across all jobs (+ = the scan ran out of time; "
                            "there may be more). Enter on a job to review its suggestions." if res else "")

    def _ex_row_menu(self) -> list:
        r = self._table_row("ex-table", getattr(self, "_ex_rows", []))
        if not r:
            return []
        kind, job, res = r
        items = []
        if res and res["items"]:
            items.append((f"🧹 Review {len(res['items'])} suggestion(s) and exclude…", lambda: self._ex_review(kind, job, res)))
        if res and res["overlaps"]:
            items.append(("🔁 Other jobs copying the same folders to the same place", lambda: self._show_text(
                "🔁 Overlapping jobs", "\n".join(res["overlaps"]) + "\n\nTwo jobs sending the same files to the same "
                "place usually just doubles the time and space. Keep one, or point the other somewhere else "
                "(that makes it a real second copy).")))
        items.append(("🔍 Scan this job again", lambda: self._ex_scan(f"{kind}:{job['name']}")))
        return items

    def _ex_review(self, kind: str, job: dict, res: dict) -> None:
        rows = [(f"{human_size(x['size']) + ('+' if not x['done'] else ''):>9}  {x['path']}\n"
                 f"           {x['why']}  →  exclude: {x['pattern']}", str(i)) for i, x in enumerate(res["items"])]
        pre = {str(i) for i, x in enumerate(res["items"]) if x["safe"]}
        hint = ("Ticked = safe to leave out (it comes back by itself). Unticked ones are your call. Excluding only "
                "affects new backups — older ones keep what they have.")

        def go(chosen: list[str] | None) -> None:
            if not chosen:
                return
            # (a save that ended meanwhile put a new object in the list: the excludes went into the old one, and its script back)
            now = current_job(self.state, kind, job)
            if now is None:
                self._result("🧹 Exclude", False, f"The job '{job['name']}' isn't there any more, so nothing was done.")
                return
            pats = [res["items"][int(c)]["pattern"] for c in chosen]
            cur = excl_list(now.get("excludes") or "")
            now["excludes"] = excl_text(cur + [p for p in pats if p not in cur])
            save_state(self.state)
            ok, msg = self._regenerate_job(kind, now)
            saved = sum(res["items"][int(c)]["size"] for c in chosen)
            res["items"] = [x for i, x in enumerate(res["items"]) if str(i) not in chosen]
            self._ex_show()
            self._result("🧹 Excluded", ok, (f"'{job['name']}' now leaves out {len(pats)} more thing(s) — about "
                                             f"{human_size(saved)} less to back up:\n  " + "\n  ".join(pats))
                         if ok else msg)
        self.push_screen(JobChecklistModal(f"🧹 {job['name']} — leave these out?", rows, pre, hint,
                                           "🧹 Exclude Selected", None), go)

    # ----- 🌐 All My Computers -----
    def _fleet_refresh(self) -> None:
        try:
            self.query_one("#fleet-summary", Label).update("⏳ Asking every computer (key logins only)…")
        except Exception:
            return
        self._fleet_worker()

    @work(thread=True, exclusive=True, group="fleet")
    def _fleet_worker(self) -> None:
        hosts = self.call_from_thread(self._health_all_hosts)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            res = list(ex.map(lambda x: (x[0], x[1], x[2], fetch_fleet(x[2])), hosts))
        self.call_from_thread(self._fleet_show, res)

    def _fleet_show(self, res: list) -> None:
        self._fleet_rows = res
        try:
            t = self.query_one("#fleet-table", DataTable)
        except Exception:
            return
        t.clear()
        mine = APP_VERSION
        n_ok = n_warn = n_bad = 0
        for _key, label, _h, d in res:
            if d.get("error"):
                n_bad += 1
                t.add_row("❌", label, d["error"], "", "", "", "", "", "")
                continue
            s = fleet_summary(d)
            n_ok += s["grade"] == "✅"
            n_warn += s["grade"] == "🟡"
            n_bad += s["grade"] == "❌"
            ver = d["version"] or ("—" if not d["configured"] else "?")
            if d["version"] and d["version"] != mine:
                vt = lambda v: tuple(int(x) for x in re.findall(r"\d+", v))  # noqa: E731
                ver += " (older)" if vt(d["version"]) < vt(mine) else " (newer)"
            age = lambda ts: fmt_age((s["now"] - ts) / 86400) if ts else "never"  # noqa: E731
            t.add_row(s["grade"], label, s["why"][:70], ver, str(s["jobs"]), str(len(s["bad"])), age(s["newest"]),
                      age(s["oldest"]), f"{s['disk']}%", )
        self.query_one("#fleet-summary", Label).update(
            f"✅ {n_ok} fine · 🟡 {n_warn} need a look · ❌ {n_bad} failing or unreachable — "
            f"checked {time.strftime('%H:%M')}. Hosts come from the SSH page; Enter on one for its jobs.")

    def _fleet_row_menu(self) -> list:
        r = self._table_row("fleet-table", getattr(self, "_fleet_rows", []))
        if not r:
            return []
        _key, label, h, d = r

        def details() -> None:
            if d.get("error"):
                self._show_text(f"🌐 {label}", d["error"])
                return
            s = fleet_summary(d)
            lines = [f"{label}  —  {s['why']}", f"backupmanager: {d['version'] or 'not found'}", ""]
            for u in sorted(d["units"], key=lambda u: (u["kind"], u["unit"])):
                when = fmt_age((s["now"] - u["end"]) / 86400) if u["end"] else "never finished"
                flag = "❌" if u in s["bad"] else ("🟡" if u in s["stale"] else "✅")
                lines.append(f"{flag} {u['unit']}  ({u['scope']}, {u['kind']})  last ended {when}, "
                             f"{u['active']}, result {u['result'] or '—'}")
            lines += ["", "Disks: " + ", ".join(f"{m} {p}%" for m, p in d["disks"])]
            self._show_text(f"🌐 {label}", "\n".join(lines))
        items = [("🔍 Its jobs and what's wrong", details)]
        if h is not None:
            items.append(("🖥 Open an SSH session", lambda: self._ssh_open_session(h, "")))
            bad = [] if d.get("error") else fleet_summary(d)["bad"]
            if bad:
                u = bad[0]
                sc = "--user " if u["scope"] == "user" else ""
                items.append((f"📜 Show the log of {u['unit']}", lambda: self._ssh_open_session(
                    h, f"journalctl {sc}-u {u['unit']} -n 80 --no-pager; read -r -p 'Enter to close' _")))
        else:
            items.append(("🛟 Open this computer's Recovery Scorecard", lambda: self._switch_to_view("view-recovery")))
        items.append(("🔄 Check again", self._fleet_refresh))
        return items

    # ----- 🔐 rclone crypt: guided -----
    def _crypt_setup(self, remote: str, then=None, intro: str = "", on_cancel=None, typed: bool = False) -> None:
        """Create '<remote>-crypt': everything put there is encrypted (contents and names) before it leaves."""
        r = remote.rstrip(":")
        fields = [
            {"kind": "note", "value": (intro + "\n" if intro else "") + (
                f"An encrypted remote on top of [bold]{r}:[/bold]: whatever is saved through it is encrypted on this "
                f"computer first — contents and file names — so {r} only sees scrambled files. Use the encrypted "
                f"remote for syncs and mounts; keep the plain [bold]{r}:[/bold] for files you want to see on the "
                "provider's website.")},
            {"kind": "input", "id": "name", "label": "Name of the encrypted remote:", "value": f"{r}-crypt"},
            {"kind": "select", "id": "where", "label": "Store the encrypted files in:", "value": "folder",
             "options": [(f"A folder of its own on {r} (recommended)", "folder"),
                         (f"The whole of {r} (not recommended: encrypted and plain files get mixed)", "root")]},
            {"kind": "input", "id": "folder", "label": "Folder name:", "value": "encrypted"},
            {"kind": "select", "id": "pw", "label": "Passwords:", "value": "mine" if typed else "gen",
             "options": [("Make strong ones for me (shown once — save them)", "gen"), ("I'll type my own", "mine")]},
            {"kind": "input", "id": "pw1", "label": "Password (if typing your own — 12+ characters):", "value": "",
             "password": True},
            {"kind": "input", "id": "pw1b", "label": "The same password again:", "value": "", "password": True},
            {"kind": "input", "id": "pw2", "label": "Second password / salt (optional, adds strength):", "value": "",
             "password": True},
            {"kind": "input", "id": "pw2b", "label": "The second password again:", "value": "", "password": True},
            {"kind": "note", "value": "[bold red]Lose these passwords and the encrypted files can't be read by anyone "
                                      "— not by you either.[/bold red] Keep them in a password manager or on paper."},
        ]
        existing = set(rclone_config_dump())

        def validate(v: dict) -> str | None:
            n = v["name"].strip().rstrip(":")
            if not re.match(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$", n):
                return "Use letters, digits, - _ . for the name."
            if n in existing:
                return f"There's already a remote called {n}."
            if v["where"] == "folder" and not v["folder"].strip().strip("/"):
                return "Give the folder a name (e.g. encrypted)."
            if v["pw"] == "mine" and len(v["pw1"]) < 12:
                return "Use at least 12 characters (or let it make one)."
            if v["pw"] == "mine" and v["pw1"] != v["pw1b"]:
                return "The two passwords aren't the same. Type them again."
            if v["pw"] == "mine" and v["pw2"] != v["pw2b"]:
                return "The second password (salt) isn't the same in both boxes. Type it again, or leave both empty."
            return None

        def go(v: dict | None) -> None:
            if not v:
                if on_cancel:
                    on_cancel()
                return
            n = v["name"].strip().rstrip(":")
            target = f"{r}:" + (v["folder"].strip().strip("/") if v["where"] == "folder" else "")
            pw1 = v["pw1"] if v["pw"] == "mine" else secrets.token_urlsafe()
            pw2 = v["pw2"] if v["pw"] == "mine" else secrets.token_urlsafe()
            ok, msg = create_crypt_remote(n, target, pw1, pw2)
            if not ok:
                self._result("🔐 Encrypted remote", False, f"rclone couldn't create it:\n{msg}" +
                             ("\n\nThe sync job wasn't saved — ➕ add it again." if on_cancel else ""))
                return
            log_activity("Remote", f"Encrypted remote '{n}:' created on {target}")
            self.refresh_all()
            text = (f"Created {n}:  →  encrypts into {target}\n\n"
                    f"  Password:          {pw1}\n" + (f"  Password 2 (salt): {pw2}\n" if pw2 else "") +
                    "\nSave both NOW (password manager or paper). rclone keeps them in rclone.conf, but only "
                    "scrambled — anyone with that file can read them, so encrypt your config backups.\n\n"
                    f"To read the files on another computer: rclone config → new remote → type crypt → "
                    f"remote = {target}, filename encryption standard, encrypt directory names yes, and these "
                    "two passwords. They're also in your config backups (and the standalone restore script puts "
                    "them back).")
            self.push_screen(ResticSnapshotsModal("🔐 Save these passwords now", text),
                             lambda _r=None: then(n) if then else None)
        self.push_screen(FormModal(f"🔐 Encrypted folder on {r}:", fields, "Create", "success", validate), go)

    def _has_crypt_remotes(self) -> bool:
        try:
            return any(r.get("type") == "crypt" for r in getattr(self, "remotes_list", []))
        except Exception:  # noqa: BLE001
            return False

    def _crypt_selected_remote(self) -> None:
        name = self._rclone_selected_name()
        if not name:
            self.set_status("Select a remote first.")
            return
        t = remote_type(name)
        if t == "crypt":
            self._result("🔐 Already encrypted", True, f"{name}: is itself an encrypted remote (on "
                         f"{crypt_wrappers().get(name, '?')}).")
            return
        if t in CRYPT_SKIP_TYPES:
            self._result("🔐 Encryption", False, f"{name}: is a {t} remote — add encryption on the cloud remote it "
                         "uses instead.")
            return
        c = crypt_for(name)
        if c:
            self._confirm(f"{name}: already has an encrypted folder", f"'{c}:' encrypts into "
                          f"{crypt_wrappers().get(c)}. Make another one?", "Make another",
                          lambda: self._crypt_setup(name), variant="primary")
            return
        self._crypt_setup(name)

    def _browse_selected_remote(self) -> None:
        """📂 Look around inside a remote: its folders and files, with sizes (read-only — nothing is changed)."""
        name = self._rclone_selected_name()
        if not name:
            self.set_status("Select a remote first.")
            return
        if not self.require_dep_ids(["rclone"], "Browse a remote"):
            return
        self.push_screen(FolderBrowserModal(f"{name}:", f"{name}:", "", title="📂 Browse", browse_only=True))

    def _crypt_offer_after_new_remote(self, name: str, then=None) -> None:
        """'Add encryption?' for a remote that was just made. then(): what to ask next (once this is answered)."""
        after = then or (lambda: None)
        if remote_type(name) in CRYPT_SKIP_TYPES or crypt_for(name):
            after()
            return
        self._menu_fns(f"🔐 {name}: is ready. Add an encrypted folder on it too?\n"
                       "Syncs and mounts put plain files on the provider; an encrypted remote encrypts contents "
                       "and names first. (restic / borg / kopia backups are encrypted already.)", [
                           (f"🔐 Yes — make '{name}-crypt:' (an encrypted folder on {name}:)…",
                            lambda: self._crypt_setup(name, then=lambda _n: after())),
                           (f"✖ No — keep {name}: plain (add encryption any time: Remotes › 🔐 Add Encryption…)",
                            after)])

    def _crypt_ask_new_sync(self, res: dict, plain: list[str]) -> None:
        """A new sync to a cloud remote, before it's saved: encrypt the files there, or keep them plain because you
        trust the place (remembered), or plain just this once. A two-way job into a folder that already has files
        can't start in an encrypted folder (it would start empty there), so it's only told."""
        remote = plain_cloud_remote(plain[0])
        not_saved = lambda: self.set_status("The sync job wasn't saved — ➕ add it again when you're ready.")

        def go(r: dict) -> None:
            self._save_sync_job({**r, "_crypt_asked": [*(r.get("_crypt_asked") or []), remote]}, None)

        def encrypt() -> None:
            def switch(crypt: str) -> None:
                r = set_sync_dests(dict(res), [crypt_switch_spec(d, crypt) if plain_cloud_remote(d) == remote else d
                                               for d in sync_dests(res)])
                why = self._validate_sync_job(r, None)      # (the new place: another job may already use it)
                if why:
                    self._result("🔐 Encrypted folder", False, why + "\nThe sync job wasn't saved.")
                    return
                go(r)
            c = crypt_for(remote)
            if c:
                switch(c)
            else:
                self._crypt_setup(remote, switch, f"For the new sync job '{res.get('label') or res['source']}'.",
                                  on_cancel=not_saved)

        def trust() -> None:
            self.state.setdefault("remote_trust", {})[remote] = "trusted"
            save_state(self.state)
            log_activity("Settings", f"{remote}: trusted with plain files", "")
            go(res)

        def ask(has_files: bool) -> None:
            own = remote_type(remote) in SELF_HOSTED_TYPES
            costs = ("Encrypted means: the files there are scrambled — you can't open, edit or share them in "
                     f"{remote}'s web page or app, and it can't search or preview them. Lose the encryption "
                     "password and nobody can read them (it's on 🔑 the printable password page).")
            head = (f"🔐 This sync keeps your files on {remote} as they are." +
                    (" Is it your own server, or one you trust? Then plain files are fine — and you can edit them "
                     "in its web page." if own else f" {remote}'s provider can read them."))
            items = []
            if has_files:
                head += (f"\n(The folder there already has files: a two-way sync can't switch to an encrypted folder "
                         "without moving them — it would start empty.)")
            else:
                items.append((f"🔐 Encrypt them on {remote}" + (f" (use '{crypt_for(remote)}:')" if crypt_for(remote)
                                                                  else "…"), encrypt))
            items += [(f"🏠 I trust {remote} — keep plain files (my own server / I want to edit them in its web page)",
                       trust),
                      ("Plain files, just for this job", lambda: go(res)),
                      ("✖ Cancel — don't save the job yet", not_saved)]
            fns = [fn for _l, fn in items]
            self.push_screen(ActionMenuModal([(lbl, str(i)) for i, (lbl, _f) in enumerate(items)],
                                             title=head + "\n" + costs),
                             lambda v: fns[int(v)]() if v is not None else not_saved())

        if res.get("mode") == "bisync":
            def look() -> None:
                has = False
                for d in plain:
                    rc, out = _run_quiet(["rclone", "lsf", "--max-depth", "1", d], timeout=60)
                    has = has or (rc == 0 and bool(out.strip()))
                self.call_from_thread(ask, has)
            self.set_status(f"⏳ Looking at {remote}…")
            self.run_worker(look, thread=True, group="crypt-look")
        else:
            ask(False)

    def _crypt_offer_sync(self, job: dict) -> None:
        """A new sync job copying to a plain cloud remote: offer to send it to an encrypted folder instead."""
        dests = [d for d in sync_dests(job) if plain_cloud_remote(d) and not remote_trusted(self.state, d)]
        if not dests or job.get("mode") == "bisync" or job not in self.state.get("syncs", []):
            return
        remote = plain_cloud_remote(dests[0])

        def switch(crypt: str) -> None:
            nonlocal job
            now = current_job(self.state, "sync", job)      # (saved anew or removed while this window was open)
            if now is None:
                self._result("🔐 Encrypted", False, "That job isn't there any more, so nothing was done.")
                return
            job = now
            if job.get("trigger") == "cron-root" and not self._prime_sudo():
                self._result("🔐 Encrypted", False, "Root runs this sync, so this needs sudo, and it wasn't given. Nothing was changed.")
                return
            old = json.loads(json.dumps(job))
            set_sync_dests(job, [crypt_switch_spec(d, crypt) if plain_cloud_remote(d) == remote else d
                                 for d in sync_dests(job)])
            ok, msg = apply_sync_job(self.state, job, old)
            if not ok:      # (listed as encrypted while its script went on copying plain files)
                bad = sync_put_back(self.state, job, old)
                msg = f"Not switched: it still copies plain files to {remote}. {msg}" + (f"\n{bad}" if bad else "")
            for d in sync_dests(job) if ok else []:
                if d.startswith(crypt + ":"):
                    ensure_sync_marker(d, self.state.get("mounts", []), create_folder=True)
            save_state(self.state)
            self.refresh_all()
            self._result("🔐 Encrypted", ok, f"'{job.get('label') or job['id']}' now copies to {job['dest']} — "
                         f"{remote} only sees encrypted files." if ok else msg)

        def yes() -> None:
            c = crypt_for(remote)
            if c:
                switch(c)
            else:
                self._crypt_setup(remote, switch, f"For the sync job '{job.get('label') or job['id']}'.")
        def trust() -> None:
            self.state.setdefault("remote_trust", {})[remote] = "trusted"
            save_state(self.state)
            self.refresh_all()
        self._menu_fns(f"🔐 This sync puts your files on {remote} as they are — the provider can read them.\n"
                       "Send them to an encrypted folder there instead? The files already copied stay where they are "
                       "(plain) until you delete them there.", [
                           (f"🔐 Yes — encrypt them on {remote}" + (f" (use '{crypt_for(remote)}:')"
                                                                     if crypt_for(remote) else "…"), yes),
                           (f"🏠 I trust {remote} — plain files are fine there (don't ask again)", trust),
                           ("No — not now", lambda: None)])

    def _crypt_offer_backup(self, kind: str, job: dict) -> None:
        """A new backup to a cloud remote: restic is encrypted already (advanced option); unencrypted tar isn't."""
        repo = job.get("repo", "")
        remote = plain_cloud_remote(repo)
        if not remote or (kind == "tar" and job.get("encrypt")) or kind not in ("restic", "tar"):
            return
        if kind == "restic" and job.get("import_existing"):
            return      # (its backups are there already: an empty encrypted folder isn't that repository — every run failed)

        def switch(crypt: str) -> None:
            nonlocal job
            now = current_job(self.state, kind, job)      # (saved anew or removed while this window was open)
            if now is None or now.get("repo") != repo:
                self._result("🔐 Encrypted", False, "That job was changed or removed meanwhile, so nothing was done.")
                return
            job = now
            job["repo"] = crypt_switch_spec(repo, crypt)
            save_state(self.state)
            ok, msg = self._regenerate_job(kind, job)
            self.refresh_all()
            self._result("🔐 Encrypted", ok, f"'{job['name']}' now backs up to {job['repo']}." if ok else msg)

        def yes() -> None:
            c = crypt_for(remote)
            if c:
                switch(c)
            else:
                self._crypt_setup(remote, switch, f"For the backup job '{job['name']}'.")
        if kind == "restic":
            self._menu_fns(f"🔐 '{job['name']}' goes to {remote}:. restic already encrypts everything — contents "
                           "and file names — before it leaves, so the provider only sees scrambled data.", [
                               ("✅ Keep it as it is (recommended)", lambda: None),
                               (f"Advanced: also put it inside an encrypted rclone folder on {remote} "
                                "(a second password to keep safe)…", yes)])
        else:
            self._menu_fns(f"🔐 '{job['name']}' writes plain .tar archives to {remote}: — the provider can read "
                           "them. Encrypt them there?", [
                               (f"🔐 Yes — store them in an encrypted folder on {remote}…", yes),
                               ("No — leave them as they are", lambda: None)])

    # ----- 🔀 merge jobs that back up the same folders to different places -----
    def _size_check(self, kind: str, job: dict) -> None:
        """A new job: how big is what it copies, how fast it changes, will it fit where it goes — measured in the
        background (≤ 30 s), told once. Nothing is changed."""
        if kind == "sync":
            srcs = [job["source"]] if not is_remote_location(job.get("source", "")) and \
                not is_ssh_location(job.get("source", "")) else []
            places, skip = sync_dests(job), job.get("skip") or []
        else:
            srcs, skip = job_sources(job), []
            places = [r["repo"] for r in restic_repos(job) if not r.get("disabled")]
        if not srcs:
            return
        name = job.get("label") or job.get("name") or job.get("id")

        def work() -> None:
            try:
                m = measure_tree(srcs, skip)
                if kind != "sync" and job.get("name"):     # (the forecast window shows what each backup copies)
                    self.state.setdefault("src_sizes", {})[f"{kind}:{job['name']}"] = {
                        "bytes": m["bytes"], "files": m["files"], "partial": m["partial"], "time": time.time()}
                dests = []
                for p in places:
                    bare = p.removeprefix("rclone:")
                    if dest_not_mounted(p):
                        dests.append((p, None, None, "unmounted"))
                        continue
                    free, total = dest_space(p, self.state)
                    dests.append((p, free, total, remote_type(bare) if is_rclone_remote(bare) else ""))
                # (a sync to a place that already holds earlier copies: those aren't copied again)
                have = {p: b for p in places if kind == "sync" and (b := dest_existing_bytes(p))}
                sev, text = size_check(kind, m, dests, have)
            except Exception as e:  # noqa: BLE001 — only a heads-up: never take the app down
                sev, text = "ok", f"(couldn't measure it: {e})"
            self.call_from_thread(show, sev, text)

        def show(sev: str, text: str) -> None:
            if sev == "warn":
                self._result(f"📏 '{name}': check the space first", False, text)
            else:
                self.notify(text, title=f"📏 '{name}'", timeout=20)
        self.run_worker(work, thread=True, group="size-check")

    def _overlap_notice(self, kind: str, name: str) -> None:
        """A new backup job covering folders another job backs up: said once, as a note (nothing is changed)."""
        pool = self.state.get("restic_jobs", []) if kind == "restic" else \
            [j for j in self.state.get("backup_jobs", []) if j.get("engine", "borg") == kind]
        job = next((j for j in pool if j.get("name") == name), None)
        notes = backup_overlaps(self.state, kind, job) if job else []
        if job:
            self.set_timer(1.5, lambda: self._size_check(kind, job))
        if notes:
            self.notify("\n".join(notes[:3]), title=f"'{name}' and your other backups",
                        severity="warning" if any(n.startswith("⚠️") for n in notes) else "information", timeout=20)

    def _offer_merge(self, name: str, kind: str = "restic") -> None:
        for c in merge_candidates(self.state):
            if c["kind"] == kind and name in (c["a"]["name"], c["b"]["name"]):
                other = c["b"] if c["a"]["name"] == name else c["a"]
                new = c["a"] if other is c["b"] else c["b"]
                self._menu_fns(
                    f"🔀 '{name}' backs up the same folders as {kind} job '{other['name']}' — just to a different "
                    "place.\nOne job with both destinations runs once, on one schedule, with one database dump.", [
                        (f"🔀 Merge: make '{name}'s destination a second destination of '{other['name']}'…",
                         lambda: self._merge_dialog(other, new, kind)),
                        ("Keep them as two separate jobs", lambda: None)])
                return

    def _offer_sync_merge(self, job_id: str) -> None:
        for c in sync_merge_candidates(self.state):
            if job_id in (c["a"]["id"], c["b"]["id"]):
                other = c["b"] if c["a"]["id"] == job_id else c["a"]
                new = c["a"] if other is c["b"] else c["b"]
                self._menu_fns(
                    f"🔀 Sync '{sync_name(new)}' copies the same folder as '{sync_name(other)}' — just to a "
                    "different place.\nOne sync with both destinations: one schedule or watcher, one status.", [
                        (f"🔀 Merge into '{sync_name(other)}'…", lambda: self._merge_sync_dialog(other, new)),
                        ("Keep them as two separate syncs", lambda: None)])
                return

    def _jobs_of(self, kind: str) -> list:
        return self.state.get("restic_jobs", []) if kind == "restic" else self.state.get("backup_jobs", [])

    def _merge_dialog(self, a: dict, b: dict, kind: str = "restic") -> None:
        pool = self._jobs_of(kind)
        if a is b or a not in pool or b not in pool:
            return
        fields = [
            {"kind": "select", "id": "keep", "label": "Keep running:", "value": a["name"],
             "options": [(f"'{a['name']}' (takes over '{b['name']}'s destination)", a["name"]),
                         (f"'{b['name']}' (takes over '{a['name']}'s destination)", b["name"])]},
        ]
        if kind == "restic":
            clash = env_login_clash(a, b)
            opts = [("Its own backup from the folders (independent; files read once per destination)", "backup")]
            if not clash:
                # (the cost, said where it's chosen: restic copy can't reuse what the other repository already holds
                # — up to twice the space there — and its first run sends the whole history once)
                opts.append(("A copy of the first destination's new snapshots (files read once; restic 0.14+). "
                             "Into a repository that already has backups it can take up to twice the space there, "
                             "and its first run sends the whole history once", "copy"))
            fields.append({"kind": "select", "id": "mode", "label": "The other destination gets:", "value": "backup",
                           "options": opts})
            if clash:
                fields.append({"kind": "note", "value": "[dim]A copy isn't offered: both jobs need a login of the same "
                                                        f"kind ({', '.join(clash[:4])}) and restic can only use one "
                                                        "for both repositories.[/dim]"})
        elif kind == "tar":
            fields.append({"kind": "note", "value": "[dim]The archive is packed and compressed once, then copied to "
                                                    "the other destination.[/dim]"})
        sa, sb = a.get("schedule") or "daily", b.get("schedule") or "daily"
        if sa != sb:
            fields.append({"kind": "select", "id": "schedule", "label": "One schedule for both:", "value": sa,
                           "options": [(f"{sa}  ('{a['name']}'s)", sa), (f"{sb}  ('{b['name']}'s)", sb)]})
            fields.append({"kind": "note", "value": "[dim]The more often it runs, the more often both destinations "
                                                    "get a backup (more uploads to a cloud one).[/dim]"})
        if sorted(_excl(a)) != sorted(_excl(b)):
            fields.append({"kind": "select", "id": "excl", "label": "Exclude rules differ:", "value": "union",
                           "options": [("Combine them (both skip what either skipped)", "union"),
                                       ("Use the kept job's rules", "keep")]})

        def go(v: dict | None) -> None:
            if not v:
                return
            keep, other = (a, b) if v["keep"] == a["name"] else (b, a)
            schedule = v.get("schedule") or keep.get("schedule") or "daily"
            excl = v.get("excl", "keep")
            mode = v.get("mode", "backup")
            plan = merge_plan_text(keep, other, schedule, excl, mode, kind)

            def do() -> None:
                ok, msg = self._merge_apply(kind, keep, other, schedule, excl, mode)
                if not ok:
                    self._result("🔀 Merge", False, ("Not merged" if "couldn't be put back" in msg else "Nothing changed") +
                                 f" — couldn't write the merged job: {msg}")
                    return
                save_state(self.state)
                self.refresh_all()
                if msg:
                    self.notify(msg, severity="warning", timeout=20)
                self._result("🔀 Merged", True,
                             f"'{keep['name']}' now backs up to {len(restic_repos(keep))} destinations; "
                             f"'{other['name']}' is in Removed Jobs.\n\n{plan}")

            def first() -> None:
                found = self._merge_root_commands(kind, keep, [other])
                self._root_commands_ask(found, do) if found else do()
            self._confirm(f"🔀 Merge '{other['name']}' into '{keep['name']}'?", plan, "🔀 Merge", first,
                          variant="warning")
        self.push_screen(FormModal(f"🔀 Merge {kind} jobs '{a['name']}' and '{b['name']}'", fields, "Next ›",
                                   "primary"), go)

    def _merge_root_commands(self, kind: str, keep: dict, others: list[dict]) -> list[tuple[str, dict, list[str]]]:
        """The folded-in jobs' commands root doesn't run under this one yet: asked about before the merge, never left out of it unsaid."""
        if kind not in ("sync", "backrest"):
            return []
        both = {**keep, "pre_steps": [x for j in (keep, *others) for x in j.get("pre_steps") or []]}
        if not root_commands(kind, both) or not self._prime_sudo():
            return []
        new = root_commands_new(kind, both)
        return [(kind, both, new)] if new else []

    def _merge_apply(self, kind: str, keep: dict, other: dict, schedule: str, excl: str, mode: str) -> tuple[bool, str]:
        """Fold one backup job into another: settings, files, timers. Rolls back if the files can't be written."""
        if kind == "backrest":
            if not self._prime_sudo():
                return False, "sudo is needed (the plans run as root)"
            before = json.loads(json.dumps(keep))
            keep.setdefault("merged_plans", []).append({k: v for k, v in other.items() if k != "merged_plans"})
            keep["merged_plans"] += other.get("merged_plans") or []
            # (➕ added folders of either: to every destination that reads the real folders)
            added = list(dict.fromkeys((keep.get("added_paths") or []) + (other.get("added_paths") or [])))
            for d in keep["merged_plans"]:
                d.pop("added_paths", None)
            br_set_added(keep, added)
            keep["schedule"] = schedule or keep.get("schedule", "")
            # one of them ran on its schedule: the merged plan does too (a paused duplicate mustn't pause all)
            keep["timer_enabled"] = bool(keep.get("timer_enabled", True) or other.get("timer_enabled", True))
            unlock_on = merge_auto_unlock(keep, other)
            # both plans' pre-backup steps (a database dump…) run before the merged plan
            careful_merge(keep, other, "backrest")
            left = br_notes_hand_over(other, keep)      # (before its timer can run: a backup kept for 30 days stays kept)
            if left:
                keep.clear()
                keep.update(before)
                return False, left
            have = {_step_key(x) for x in keep.get("pre_steps") or []}
            for st in other.get("pre_steps") or []:
                if _step_key(st) not in have:
                    keep.setdefault("pre_steps", []).append(st)
                    have.add(_step_key(st))
            if other.get("pre_steps") and other.get("pre_strict"):
                keep["pre_strict"] = True
            ok, msg = install_br_job(keep, None)
            if ok and (keep.get("pre_steps") != before.get("pre_steps") or
                       keep.get("pre_strict") != before.get("pre_strict")):
                ok, msg = install_pre_hook("backrest", keep)
                msg = "" if ok else msg
            if not ok:
                left = br_put_back(keep, before, steps=True)
                return False, msg + (f"\n{left}" if left else "")
            okl, msgl = install_limits("backrest", keep) if unlock_on else (True, "")
            br_unschedule(other)
            self.state["backrest_jobs"].remove(other)
            if keep["timer_enabled"]:
                br_runs_again(keep, self.state)
            return True, "" if okl else f"⚠️ its limits weren't written: {msgl}"
        pool = self._jobs_of(kind)
        before = json.loads(json.dumps(keep))
        if kind == "restic" and mode == "copy" and env_login_clash(keep, other):
            mode = "backup"    # (both need a login of the same kind: a copy could never run — its own backup instead)
        try:      # (before its files are written: its timer may run at once, and clean up a backup that was promised to stay)
            notes = held_hand_over(kind, other, keep)
        except OSError as e:
            return False, f"the notes about backups that are kept couldn't be handed over ({e.strerror or e})"
        merge_jobs(keep, other, schedule, excl, mode, kind)
        keep["timer_enabled"] = bool(before.get("timer_enabled", True) or other.get("timer_enabled", True))
        ok, msg = write_whole_job(kind, keep, self.state)      # (with the steps and limits that came with the job folded in)
        timer_only = not ok and "but timer enable failed" in msg   # the script is written; only systemd said no
        if timer_only:
            ok, msg = True, ("⚠️ its timer couldn't be switched on (" + msg.split("failed:", 1)[-1].strip()[:120] +
                             ") — turn it on from the job's row (Toggle Timer) or with "
                             f"systemctl --user enable --now {job_stem(kind, keep)}.timer")
        if not ok:
            hand_over_undo(notes)
            keep.clear()
            keep.update(before)
            if not keep.get("limits"):
                for f in (limits_path(kind, keep), unlock_flag_path(kind, keep)):
                    with contextlib.suppress(OSError):
                        f.unlink()
            okb, msgb = write_whole_job(kind, keep, self.state)
            return False, msg + ("" if okb or "but timer enable failed" in msgb else
                                 f"\n⚠️ '{keep['name']}' couldn't be put back as it was either ({msgb}): open it with ✏️ Edit and save it.")
        pool.remove(other)
        # (a removed job's "there's a breadcrumb at its destination" is forgotten, unless another job uses it by the settings on the disk. This
        # job has it now, and they don't say so yet: without the note its next run took the bare folder of an unplugged drive)
        seen = {f: f.read_bytes() for f in (CRUMB_STATE_DIR / f"{c['id']}.seen" for c in keep.get("crumbs") or []) if f.exists()}
        if kind == "restic":
            remove_restic_job_files(other["name"], other)
        else:
            remove_backup_job_files(kind, other["name"], other)
        for f, was in seen.items():
            with contextlib.suppress(OSError):
                if not f.exists():
                    f.write_bytes(was)
        for base in (check_unit_base(kind, other), drill_unit_base(kind, other)):
            run_systemctl_user("disable", "--now", f"{base}.timer")
            for ext in ("timer", "service"):
                (SYSTEMD_USER_DIR / f"{base}.{ext}").unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        return True, msg if timer_only else ""

    def _merge_all(self) -> None:
        groups = merge_groups(self.state)
        if not groups:
            bl = merge_blockers(self.state)
            self._result("🔀 Merge all", True, "Nothing to merge: no two backup jobs (or one-way syncs) of the same "
                         "kind copy the same folders to different places." +
                         ("\n\nThese back up the same folders but stay separate:\n" + "\n".join(bl) if bl else ""))
            return
        has_restic = any(g["kind"] == "restic" for g in groups)
        has_jobs = any(g["kind"] != "sync" for g in groups)
        fields = [{"kind": "note", "value": f"Found {len(groups)} group(s) of jobs that back up the same folders to "
                                            "different places. Each group becomes ONE job with all their "
                                            "destinations — the one with the most destinations stays. Every "
                                            "destination keeps its own history and retention rules; no backup is "
                                            "touched. (A rule like 'keep the last 30' covers less time on a faster "
                                            "schedule — the preview says where.)"}]
        if has_jobs:
            fields += [
                {"kind": "select", "id": "sched", "label": "Schedule of each merged job:", "value": "frequent",
                 "options": [("The most frequent one in the group (no destination gets backups less often)",
                              "frequent"), ("The schedule of the job that stays", "keep")]},
                {"kind": "select", "id": "excl", "label": "When exclude rules differ:", "value": "common",
                 "options": [("Only rules all of them had — backs up a bit more, never less", "common"),
                             ("Combine them — skips whatever any of them skipped", "union"),
                             ("The rules of the job that stays", "keep")]}]
        if has_restic:
            fields.append({"kind": "select", "id": "mode", "label": "Extra restic destinations get:", "value": "backup",
                           "options": [("Their own backup from the folders (independent)", "backup"),
                                       ("A copy of the first destination's new snapshots (files read once; into a "
                                        "repository that already has backups it can take up to twice the space; "
                                        "not where both need the same kind of login)", "copy")]})

        def go(v: dict | None) -> None:
            if v is None:
                return
            sched_rule, excl, mode = v.get("sched", "frequent"), v.get("excl", "common"), v.get("mode", "backup")
            plans, lines = [], []
            for g in groups:
                keep, others, sched, notes = merge_group_plan(g, sched_rule, excl)
                plans.append((g, keep, others, sched))
                name = (lambda j: sync_name(j)) if g["kind"] == "sync" else (lambda j: j.get("plan_id") or j["name"])
                dests = []
                for j in [keep, *others]:
                    dests += sync_dests(j) if g["kind"] == "sync" else job_dest_uris(g["kind"], j)
                lines.append(f"🔀 {g['kind']}: '{name(keep)}' takes over " +
                             ", ".join(f"'{name(o)}'" for o in others) +
                             (f"\n     schedule {sched}" if sched else "") +
                             "".join(f"\n     {n}" for n in notes) +
                             "\n     → " + "\n       ".join(dests))
            body = ("\n\n".join(lines) + "\n\nThe jobs that are folded in are removed — their timers turned off, "
                    "a copy kept in Removed Jobs (↩ Bring Back a Removed Job brings any back). The merge itself touches "
                    "nothing at any destination.")

            def do() -> None:
                res = []
                for g, keep, others, sched in plans:
                    # (a sync that only ran by hand, listed first, stopped a nightly one)
                    best = sync_most_often(g["jobs"]) if g["kind"] == "sync" else None
                    for o in others:
                        if g["kind"] == "sync":
                            old = json.loads(json.dumps(keep))
                            merge_syncs(keep, o, o if o is best else keep)
                            ok, msg = apply_sync_job(self.state, keep, old)
                            if ok:
                                taken, gone = take_down_sync_job(self.state, o)
                                if not taken:   # (root still runs it: the merge is undone — two jobs on the same
                                    left = sync_put_back(self.state, keep, old)   # place would sync it twice)
                                    ok, msg = False, ("root's schedule for it couldn't be taken down, so nothing was "
                                                      "merged: " + "; ".join([*gone, *([left] if left else [])]))
                                else:
                                    okh, mh = install_pre_hook("sync", keep)
                                    if not okh:
                                        msg = f"its steps weren't written: {mh}"
                            else:
                                left = sync_put_back(self.state, keep, old)
                                msg += f" {left}" if left else ""
                            res.append(("✅" if ok else "❌") + f" sync '{sync_name(o)}' → '{sync_name(keep)}'"
                                       + ("" if ok and "steps weren't" not in msg else f": {msg}"))
                            continue
                        dk = {repo_key(u) for u in job_dest_uris(g["kind"], keep)}
                        if dk & {repo_key(u) for u in job_dest_uris(g["kind"], o)}:
                            res.append(f"⏭ '{o['name']}' skipped: it shares a destination with '{keep['name']}'")
                            continue
                        ok, msg = self._merge_apply(g["kind"], keep, o, sched, excl, mode)
                        res.append(("✅" if ok else "❌") + f" {g['kind']} '{o['name']}' → '{keep['name']}'"
                                   + ((f"\n     {msg}" if msg else "") if ok else
                                      (": not merged" if "couldn't be put back" in msg else ": nothing changed") +
                                      f" — couldn't write the merged job's files: {msg}"))
                    save_state(self.state)
                log_activity("Merge", f"Merged {sum(r.startswith('✅') for r in res)} job(s) into their twins",
                             "\n".join(res))
                self.refresh_all()
                bl = merge_blockers(self.state)
                self._result("🔀 Merge all", all(not r.startswith("❌") for r in res), "\n".join(res) + (
                    "\n\nStill separate, though they back up the same folders:\n" + "\n".join(bl) if bl else ""))
            def first() -> None:
                found = [x for g, keep, others, _s in plans for x in self._merge_root_commands(g["kind"], keep, others)]
                self._root_commands_ask(found, do) if found else do()
            self._confirm(f"🔀 Merge {len(groups)} group(s)?", body, "🔀 Merge them all", first, variant="warning")
        self.push_screen(FormModal("🔀 Merge all duplicate jobs", fields, "Next ›", "primary"), go)

    def _merge_sync_dialog(self, a: dict, b: dict) -> None:
        syncs = self.state.get("syncs", [])
        if a is b or a not in syncs or b not in syncs:
            return
        trig = lambda j: f"{SYNC_TRIGGER_SHORT.get(j.get('trigger', 'manual'), j.get('trigger'))}" + (  # noqa: E731
            f" {j.get('schedule')}" if j.get("trigger", "").startswith("cron") else "")
        fields = [{"kind": "select", "id": "keep", "label": "Keep running:", "value": a["id"],
                   "options": [(f"'{sync_name(a)}' (takes over '{sync_name(b)}'s destination)", a["id"]),
                               (f"'{sync_name(b)}' (takes over '{sync_name(a)}'s destination)", b["id"])]}]
        if (a.get("trigger"), a.get("schedule")) != (b.get("trigger"), b.get("schedule")):
            fields.append({"kind": "select", "id": "when", "label": "Runs:", "value": a["id"],
                           "options": [(f"{trig(a)}  ('{sync_name(a)}'s)", a["id"]),
                                       (f"{trig(b)}  ('{sync_name(b)}'s)", b["id"])]})
        fields.append({"kind": "note", "value": "[dim]rclone still compares the folder with each destination in turn "
                                                "— the gain is one schedule / watcher, one set of steps, one status."
                                                "[/dim]"})

        def go(v: dict | None) -> None:
            if not v:
                return
            keep, other = (a, b) if v["keep"] == a["id"] else (b, a)
            when = a if v.get("when", keep["id"]) == a["id"] else b
            dests = sync_dests(keep) + [d for d in sync_dests(other) if d not in sync_dests(keep)]
            plan = (f"'{sync_name(keep)}' keeps running and copies {keep.get('source')} to:\n" +
                    "\n".join(f"  • {d}" for d in dests) + f"\n\nRuns: {trig(when)}\nPre-sync steps: both syncs' steps."
                    f"\n\n'{sync_name(other)}' is removed (a copy goes to Removed Jobs). The .sync safety markers "
                    "at each destination stay valid. Nothing at any destination is touched by the merge itself."
                    + "".join("\n• " + x for x in sync_merge_notes(keep, other)))

            def do() -> None:
                old = json.loads(json.dumps(keep))
                merge_syncs(keep, other, when)
                ok, msg = apply_sync_job(self.state, keep, old)
                if not ok:
                    left = sync_put_back(self.state, keep, old)
                    self._result("🔀 Merge", False, f"{'Not merged' if left else 'Nothing changed'} — couldn't write the merged sync: {msg}" +
                                 (f"\n\n{left}" if left else ""))
                    return
                taken, gone = take_down_sync_job(self.state, other)
                if not taken:   # (root still runs the old one: undone — both would sync the place)
                    left = sync_put_back(self.state, keep, old)
                    self._result("🔀 Merge", False, f"{'Not merged' if left else 'Nothing changed'} — root's schedule for '{sync_name(other)}' "
                                 "couldn't be taken down:\n" + "\n".join(gone) + (f"\n\n{left}" if left else ""))
                    return
                okh, mh = install_pre_hook("sync", keep)
                save_state(self.state)
                self.refresh_all()
                self._result("🔀 Merged", okh, plan + ("" if okh else f"\n\n⚠️ Its steps weren't written: {mh}"))

            def first() -> None:
                found = self._merge_root_commands("sync", keep, [other])
                self._root_commands_ask(found, do) if found else do()
            self._confirm(f"🔀 Merge sync '{sync_name(other)}' into '{sync_name(keep)}'?", plan, "🔀 Merge", first,
                          variant="warning")
        self.push_screen(FormModal(f"🔀 Merge syncs '{sync_name(a)}' and '{sync_name(b)}'", fields, "Next ›",
                                   "primary"), go)

