    # ----- 🔁 replication -----
    def _rep_menu(self, fs: str) -> None:
        reps = [j for j in self.state.get("replications", []) if j["fs"] == fs]
        items = [("➕ New replication to another machine…", lambda: self._rep_new(fs))]
        for j in reps:
            items.append((f"🔁 {j['name']}: {j['source']} → {j['host']}:{j['target']}  ({j.get('schedule')})",
                          (lambda j=j: self._rep_actions(j))))
        self._menu_fns(f"🔁 {'ZFS' if fs == 'zfs' else 'Btrfs'} replication — a ready-to-use copy on another "
                       "machine, sent incrementally (only what changed)", items)

    def _rep_actions(self, j: dict) -> None:
        self._menu_fns(f"🔁 {j['name']}", self._rep_items(j))

    def _rep_items(self, j: dict) -> list:
        base = rep_unit_base(j)

        def run() -> None:
            if self._prime_sudo():
                # (one step: what it said is shown above all when it failed)
                self._run_terminal_steps([["sudo", "sh", "-c", 'systemctl start "$1"; rc=$?; journalctl -u "$1" -n 25 --no-pager; exit $rc',
                                           "sh", f"{base}.service"]],
                                         f"🔁 Replicating {j['source']} → {j['host']}:{j['target']}")

        def remove() -> None:
            if not self._prime_sudo():
                return
            remove_replication(j)
            self.state["replications"] = [x for x in self.state.get("replications", []) if x is not j]
            save_state(self.state)
            log_activity("Replication", f"Removed replication {j['name']}")
            self._srv_show()
            self._result("🔁 Removed", True, f"{j['name']} won't run again. The snapshots already sent stay on "
                         f"{j['host']} (and the {REP_PREFIX}-… ones here); delete them yourself if you don't want them.")
        return [
            ("▶ Run it now (shows the output)", run),
            ("📄 Show the script", lambda: self._show_text(f"🔁 {base}.sh", rep_script(j))),
            ("🖥 What the other machine needs (once)", lambda: self._show_text("🔁 Prepare " + j["host"],
                                                                              rep_remote_prep(j))),
            ("🗑 Remove this replication…", lambda: self._confirm(
                f"Remove replication {j['name']}?", "Its timer and script are removed. Nothing that was already "
                "sent is deleted.", "Remove", remove, variant="warning"))]

    def _rep_new(self, fs: str, source: str = "") -> None:
        hosts = [h for h in self.state.get("ssh_hosts", []) if h.get("key_file")]
        if not hosts:
            self._result("🔁 Replication", False, "Replication needs key login to the other machine (Remote & Security › SSH: "
                         "➕ Add Host) — then come back here.")
            return
        if fs == "zfs":
            rc, out = _run_quiet(["zfs", "list", "-H", "-o", "name", "-t", "filesystem,volume"], timeout=20)
            if rc != 0:
                self._result("🔁 Replication", False, "ZFS can't list its datasets on this computer right now:\n\n" + out.strip()[-600:])
                return
            names = [x for x in out.splitlines() if x]
            first = source if source in names else (names[0] if names else "")
            src_field = {"kind": "select", "id": "source", "label": "Dataset to replicate:",
                         "options": [(n, n) for n in names] or [("(no datasets found)", "")], "value": first}
            tgt_hint = "backup/" + (first.split("/")[-1] if first else "data")
        else:
            src_field = {"kind": "input", "id": "source", "label": "Btrfs subvolume to replicate (path):",
                         "value": source or "/home"}
            tgt_hint = "/srv/backup/replicas"
        fields = [
            {"kind": "note", "value": "Every run takes a snapshot here and sends only what changed since the last "
                                      "one to the other machine, which keeps a ready-to-use copy (not an archive "
                                      "to restore). Uses SSH key login; the other machine needs a one-time setup "
                                      "(shown after saving).\n" +
                                      ("Only the dataset you pick goes across, not the ones inside it: those need a "
                                       "replication of their own." if fs == "zfs" else
                                       "Subvolumes inside it aren't sent: those need a replication of their own.")},
            {"kind": "input", "id": "name", "label": "Name:", "value": ""},
            src_field,
            {"kind": "select", "id": "host", "label": "To:", "value": "0",
             "options": [(f"{h['user']}@{h['host']}:{h.get('port', 22)}", str(i)) for i, h in enumerate(hosts)]},
            {"kind": "input", "id": "target", "label": ("Dataset there (created on the first run):" if fs == "zfs"
                                                         else "Folder there (on Btrfs):"), "value": tgt_hint},
            {"kind": "select", "id": "schedule", "label": "How often:", "value": "hourly",
             "options": [("Every hour", "hourly"), ("Every 15 minutes", "*:0/15"), ("Every night 01:30",
                                                                                   "*-*-* 01:30:00"),
                         ("Only when I start it", "manual")]},
            {"kind": "input", "id": "keep", "label": "Replication snapshots to keep on each side:", "value": "7"},
            {"kind": "checkbox", "id": "sudo", "value": fs == "btrfs",
             "label": "Use sudo on the other machine (Btrfs needs it; for ZFS, delegation is shown instead)"},
        ] + ([{"kind": "checkbox", "id": "protect", "value": False,
               "label": "Protect the copy's history: this computer can only add to it — if this computer is ever "
                        "hacked, it can't delete the backups there. The copy then keeps every snapshot: thin it on "
                        "the other machine."}] if fs == "zfs" else [])

        def validate(v: dict) -> str | None:
            if not re.match(r"^[A-Za-z0-9_.-]+$", v["name"].strip()):
                return "Name: letters, digits, - _ . only."
            if any(x["name"] == v["name"].strip() for x in self.state.get("replications", [])):
                return "There's already a replication with that name."
            if not v["source"].strip() or not v["target"].strip():
                return "Fill in what to replicate and where."
            if not v["keep"].strip().isdecimal() or int(v["keep"]) < 2:
                return "Keep at least 2 (the last one is what the next run builds on)."
            if fs == "btrfs" and not v["source"].strip().strip("/"):
                return "/ itself can't be replicated: name a subvolume inside it, like /home."
            if not v["target"].strip().strip("/"):
                return "Name a folder there, not / itself."
            for what, x in (("What to replicate", v["source"].strip()), ("Where to", v["target"].strip())):
                why = rep_name_chars_problem(x)
                if why:
                    return f"{what} {why}."
            if v.get("protect") and v.get("sudo"):
                return ("Protecting the copy's history works through ZFS rights there — with sudo this computer would "
                        "act as root there and could delete it after all. Untick one of them.")
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            h = hosts[int(v["host"])]
            job = {"name": v["name"].strip(), "fs": fs, "source": v["source"].strip().rstrip("/"),
                   "user": h["user"], "host": h["host"], "port": int(h.get("port") or 22),
                   "key_file": os.path.expanduser(h["key_file"]), "target": v["target"].strip().rstrip("/"),
                   "schedule": v["schedule"], "keep": int(v["keep"]), "remote_sudo": bool(v["sudo"]),
                   **({"protect": True} if v.get("protect") else {})}
            if not self._prime_sudo():
                return

            def install() -> None:
                ok, msg = install_replication(job)
                if ok:
                    self.state.setdefault("replications", []).append(job)
                    save_state(self.state)
                    log_activity("Replication", f"Replication {job['name']}: {job['source']} → "
                                 f"{job['host']}:{job['target']}", msg)
                self._result("🔁 Replication", ok, msg + ("\n\n▶ Run it now from 🔁 Replicate… to send the first "
                                                          "(full) copy." if ok else ""))
            inside = zfs_children_left_out(self.state, job["source"], names) if fs == "zfs" else []
            left = ("⚠️ NOT copied (datasets inside it, each needs its own replication): " + ", ".join(inside[:8]) +
                    (f" and {len(inside) - 8} more" if len(inside) > 8 else "") + "\n\n") if inside else ""
            self._confirm(f"Install replication {job['name']}?", left + f"{job['source']} → {job['user']}@{job['host']}:"
                          f"{job['target']}\nSchedule: {job['schedule']} · keeps {job['keep']} snapshots each side\n\n"
                          f"A root timer runs {ROOT_LIB_DIR}/{rep_unit_base(job)}.sh (readable — 📄 Show the "
                          "script).\n\n" + rep_remote_prep(job) + "\n(Also under 🔁 Replicate… › this replication.)",
                          "Install", install, variant="primary")
        self.push_screen(FormModal(f"🔁 New {'ZFS' if fs == 'zfs' else 'Btrfs'} replication", fields, "Next ›",
                                   "primary", validate), go)

    # ----- 🏠 own servers & providers -----
    def _srv_show(self) -> None:
        try:
            t = self.query_one("#srv-table", DataTable)
        except Exception:
            return
        t.clear()
        self._srv_rows = ([("rest", s) for s in self.state.get("rest_servers", [])] +
                          [("pbs", j) for j in self.state.get("pbs_jobs", [])] +
                          [("rep", j) for j in self.state.get("replications", [])])
        for s in self.state.get("rest_servers", []):
            t.add_row("🏠 rest-server", f"{s['host']}:{s['port']}", s["data"],
                      "append-only" if s.get("append_only") else "normal", ", ".join(s.get("jobs", [])) or "—")
        for j in self.state.get("pbs_jobs", []):
            t.add_row("📦 Proxmox Backup", j["repository"], ", ".join(j["sources"]), j.get("schedule", ""), j["name"])
        for j in self.state.get("replications", []):
            t.add_row(f"🔁 {j['fs']} replication", f"{j['host']}:{j['target']}", j["source"], j.get("schedule", ""),
                      j["name"])
        if not t.row_count:
            t.add_row("", "Nothing yet — use the buttons above.", "", "", "")

    def _srv_rest_new(self) -> None:
        hosts = [h for h in self.state.get("ssh_hosts", []) if h.get("key_file")]
        if not hosts:
            self._result("🏠 rest-server", False, "This sets the server up over SSH with key login — add the machine "
                         "under Remote & Security › SSH (➕ Add Host) first.")
            return
        jobs = self.state.get("restic_jobs", [])
        fields = [
            {"kind": "note", "value": "Installs restic's rest-server on one of your machines (a NAS, a Raspberry Pi, "
                                      "an old PC) and makes it a destination. In APPEND-ONLY mode this computer can "
                                      "add backups there but never delete or change them — ransomware protection "
                                      "without any cloud account. (The machine's firewall isn't touched — open the "
                                      "port yourself if it has one.)"},
            {"kind": "select", "id": "host", "label": "On:", "value": "0",
             "options": [(f"{h['user']}@{h['host']}", str(i)) for i, h in enumerate(hosts)]},
            {"kind": "input", "id": "data", "label": "Data folder there:", "value": "/srv/restic"},
            {"kind": "input", "id": "port", "label": "Port:", "value": "8000"},
            {"kind": "input", "id": "user", "label": "Login name (one per computer):",
             "value": socket.gethostname().split(".")[0]},
            {"kind": "checkbox", "id": "ao", "value": True, "label": "Append-only (recommended)"},
            {"kind": "checkbox", "id": "loosen", "value": False,
             "label": "The server is set the other way now: change append-only for EVERY computer that uses it"},
            {"kind": "checkbox", "id": "relogin", "value": False,
             "label": "That login name exists there and is this computer's: give it a new password"},
            {"kind": "select", "id": "job", "label": "Add it as a destination of:", "value": "",
             "options": [("(no job — just set up the server)", "")] + [(j["name"], j["name"]) for j in jobs]},
        ]

        def validate(v: dict) -> str | None:
            if not v["port"].strip().isdecimal():
                return "The port is a number."
            if not re.match(r"^[A-Za-z0-9_.-]+$", v["user"].strip()):
                return "Login name: letters, digits, - _ . only."
            if not v["data"].startswith("/") or re.search(r"[\s'\"$`]", v["data"]):
                return "Data folder: a full path without spaces."
            if os.path.normpath(v["data"]) in ("/", "/home", "/root", "/etc", "/usr", "/var", "/srv", "/opt", "/mnt", "/media", "/boot",
                                               "/tmp", "/run", "/lib", "/bin", "/sbin", "/dev", "/proc", "/sys"):
                return "That folder belongs to the system: name one inside it, like /srv/restic."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            h = hosts[int(v["host"])]
            user, port, data, ao = v["user"].strip(), int(v["port"]), v["data"].strip().rstrip("/"), bool(v["ao"])
            pw = secrets.token_urlsafe()
            ssh = ["-i", os.path.expanduser(h["key_file"]), "-o", "StrictHostKeyChecking=accept-new"]
            tmpd = tempfile.mkdtemp(prefix="bm-rest-")
            (Path(tmpd) / "setup.sh").write_text(rest_server_setup_sh(user, data, port, ao, bool(v.get("loosen")), bool(v.get("relogin"))))
            pwf = Path(tmpd) / "pw"
            pwf.write_text(pw + "\n")
            pwf.chmod(0o600)
            rdir = f"/tmp/bm-rest-{secrets.token_hex(4)}"
            dest = f"{h['user']}@{h['host']}"
            P = str(h.get("port") or 22)
            ok = self._run_terminal_steps([
                ["ssh", *ssh, "-p", P, dest, f"mkdir -m 700 {rdir}"],
                ["scp", "-q", *ssh, "-P", P, str(Path(tmpd) / "setup.sh"), str(pwf), f"{dest}:{rdir}/"],
                ["ssh", "-t", *ssh, "-p", P, dest, f"sudo bash {rdir}/setup.sh; rc=$?; rm -rf {rdir}; exit $rc"]],
                f"🏠 Setting up rest-server on {h['host']} (asks for sudo there)")
            shutil.rmtree(tmpd, ignore_errors=True)
            if not ok:
                self._result("🏠 rest-server", False, "The setup on the server didn't finish — see the output above. "
                             "Nothing was changed here.")
                return
            SERVER_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
            os.chmod(SERVER_SECRETS_DIR, 0o700)
            envf = SERVER_SECRETS_DIR / f"rest-{h['host']}-{port}-{user}.env"
            write_rest_envs(self.state, envf, user, pw, h["host"], port)
            srv = {"host": h["host"], "port": port, "data": data, "user": user, "append_only": ao,
                   "env_file": str(envf), "jobs": []}
            msg = f"rest-server runs on {h['host']}:{port}{' (append-only)' if ao else ''}.\nIts login is in {envf}."
            if v["job"]:
                job = next(j for j in jobs if j["name"] == v["job"])
                base = f"rest:http://{h['host']}:{port}/{user}/"
                had, taken = place_users(self.state, job, base)
                if taken and not had:      # (another job's repository, with its own password: this one gets its own folder)
                    sub, base, had = own_place(self.state, job, lambda n: f"rest:http://{h['host']}:{port}/{user}/{n}/")
                    envf = SERVER_SECRETS_DIR / f"rest-{h['host']}-{port}-{user}-{sub}.env"
                    write_rest_env(envf, user, pw, h["host"], port, f"{sub}/")
                if not had:
                    job.setdefault("extra_repos", []).append({
                        "repo": base, "password_file": job["password_file"],
                        "env_file": str(envf), "append_only": ao, "import_existing": False, "tag": job["name"],
                        "keep_daily": job.get("keep_daily", 7), "keep_weekly": job.get("keep_weekly", 4),
                        "keep_monthly": job.get("keep_monthly", 6), "keep_yearly": job.get("keep_yearly", 0)})
                else:                      # (there already: as the server is now, or its clean-up there would fail every run)
                    for r in job.get("extra_repos", []):
                        if repo_key(r.get("repo", "")) == repo_key(base):
                            r["append_only"] = ao
                okg, m2 = generate_restic_backup_files(job, self.state)
                srv["jobs"].append(job["name"])
                msg += (f"\n\n'{job['name']}' backs up there already: it uses the new login from now on." if had and okg else
                        f"\n\n'{job['name']}' backs up there too from its next run (the repository is created "
                        "then)." if okg or "timer" in m2 else f"\n\n⚠️ Couldn't rewrite '{job['name']}': {m2}")
                if ao:
                    msg += ("\nBecause it's append-only, nothing is pruned there from here — the space grows. To "
                            "clean up once in a while, prune on the server itself (or switch append-only off for a "
                            "moment).")
            self.state.setdefault("rest_servers", []).append(srv)
            save_state(self.state)
            log_activity("Servers", f"rest-server on {h['host']}:{port}" + (" (append-only)" if ao else ""), msg)
            self._srv_show()
            self.refresh_all()
            self._result("🏠 Your own backup server", True, msg)
        self.push_screen(FormModal("🏠 Set up your own backup server (restic rest-server)", fields, "Set it up",
                                   "success", validate), go)

    def _st_row_menu(self) -> list:
        row = self._table_row("st-table", getattr(self, "_st_rows", []) or [])
        if not row:
            return []
        kind, x = row

        def press(bid: str) -> None:
            b = self.query_one(f"#{bid}", Button)
            b.post_message(Button.Pressed(b))
        if kind == "device":
            return [("🌐 Manage it in Syncthing's web page", lambda: press("btn-st-web"))]
        paused = bool(x.get("paused"))

        def toggle() -> None:
            def work() -> None:
                rc, out = syncthing_cli("config", "folders", x["id"], "paused", "set", "false" if paused else "true")
                self.call_from_thread(self._result, "🔄 Syncthing", rc == 0,
                                      (f"'{x.get('label') or x['id']}' " + ("syncs again." if paused else
                                       "is paused here — nothing is sent or received for it until you resume it."))
                                      if rc == 0 else out.strip()[-400:])
                self.call_from_thread(self._st_refresh)
            self.run_worker(work, thread=True, group="st-folder")
        pr = ((getattr(self, "st_status", None) or {}).get("problems") or {}).get(x["id"])

        def problems() -> None:
            lines = [f"State: {pr['state'] or '?'} · {pr['pull_errors']} file(s) failed to sync · {pr['need']} still "
                     "to fetch", ""] + [f"  {p_}\n      {why}" for p_, why in pr["errors"]]
            if len(pr["errors"]) >= 50:
                lines.append("  … (the first 50)")
            lines += ["", "Often: a file only another user (root) may read or write here, a name another system "
                          "doesn't allow, or a full disk. Syncthing tries again on its own."]
            self._show_text(f"⚠️ {x.get('label') or x['id']} — what didn't sync, and why", "\n".join(lines))
        return ([("⚠️ What didn't sync, and why", problems)] if pr else []) + [
                (("▶ Resume syncing this folder" if paused else "⏸ Pause syncing this folder (here)"), toggle),
                ("➕ Share it with another device…", lambda: press("btn-st-share")),
                ("🌐 More (versions, ignore patterns…) in Syncthing's web page", lambda: press("btn-st-web"))]

    def _srv_row_menu(self) -> list:
        row = self._table_row("srv-table", getattr(self, "_srv_rows", []) or [])
        if not row:
            return []
        kind, j = row
        if kind == "rep":
            return self._rep_items(j)
        if kind == "pbs":
            return self._pbs_items(j)

        def check() -> None:
            def work() -> None:
                try:
                    with socket.create_connection((j["host"], int(j["port"])), timeout=8):
                        ok, why = True, "it answers"
                except OSError as e:
                    ok, why = False, f"no answer: {e.strerror or e}"
                self.call_from_thread(self._result, "🏠 rest-server", ok, f"{j['host']}:{j['port']} — {why}.")
            self.run_worker(work, thread=True, group="srv-check")
        return [("🧪 Check it answers", check),
                ("📄 Details (data folder, mode, jobs using it)", lambda: self._show_text(
                    f"🏠 rest-server {j['host']}:{j['port']}",
                    f"Data folder on {j['host']}: {j['data']}\nMode: {'append-only (nothing can be deleted through it)' if j.get('append_only') else 'normal'}"
                    f"\nUsed by: {', '.join(j.get('jobs', [])) or 'no job yet'}\n\nIt runs on that machine; this "
                    "computer only uses it. Its own settings: rest-server's service there."))]

    def _pbs_items(self, j: dict) -> list:
        base = pbs_unit_base(j)
        return [("▶ Run it now", lambda: self._run_terminal_steps([["bash", str(SCRIPTS_DIR / f"{base}.sh")]],
                                                                   f"📦 {j['name']}")),
                ("📄 Show the script", lambda: self._show_text(base, pbs_installed_text(j))),
                ("🗑 Remove it…", lambda: self._confirm(
                    f"Remove {j['name']}?", "Its script and timer go; the backups on the server stay.", "Remove",
                    lambda: (remove_pbs_job(j), self.state.__setitem__(
                        "pbs_jobs", [x for x in self.state.get("pbs_jobs", []) if x is not j]),
                        save_state(self.state), self._srv_show()), variant="warning"))]

    def _srv_pbs_menu(self) -> None:
        items = [("➕ New Proxmox Backup Server job…", self._srv_pbs_new)]
        for j in self.state.get("pbs_jobs", []):
            base = pbs_unit_base(j)
            items.append((f"📦 {j['name']}: {', '.join(j['sources'])} → {j['repository']}", (lambda j=j, base=base:
                self._menu_fns(f"📦 {j['name']}", [
                    ("▶ Run it now", lambda: self._run_terminal_steps(
                        [["bash", str(SCRIPTS_DIR / f"{base}.sh")]], f"📦 {j['name']}")),
                    ("📄 Show the script", lambda: self._show_text(base, pbs_installed_text(j))),
                    ("🗑 Remove it…", lambda: self._confirm(f"Remove {j['name']}?", "Its script and timer go; the "
                                                         "backups on the server stay.", "Remove",
                                                         lambda: (remove_pbs_job(j), self.state.__setitem__(
                                                             "pbs_jobs", [x for x in self.state.get("pbs_jobs", [])
                                                                          if x is not j]),
                                                                  save_state(self.state), self._srv_show()),
                                                         variant="warning"))]))))
        self._menu_fns("📦 Proxmox Backup Server", items)

    def _srv_pbs_new(self) -> None:
        if not shutil.which("proxmox-backup-client"):
            self._result("📦 Proxmox Backup Server", False, "proxmox-backup-client isn't installed. Debian/Ubuntu: add "
                         "Proxmox's client repository (pbs-client) — see pbs.proxmox.com › Documentation › Backup "
                         "Client Installation — then: sudo apt install proxmox-backup-client.")
            return
        adv: dict = {}
        fields = [
            {"kind": "input", "id": "name", "label": "Name:", "value": "pbs-home"},
            {"kind": "input", "id": "repo", "label": "Repository (user@realm@server:datastore):",
             "value": "backup@pbs@pbs.lan:store1"},
            {"kind": "input", "id": "pw", "label": "Password or API token secret:", "password": True, "value": ""},
            {"kind": "input", "id": "fp", "label": "Server fingerprint (Dashboard › Show Fingerprint):", "value": ""},
            {"kind": "input", "id": "ns", "label": "Namespace (optional):", "value": ""},
            {"kind": "textarea", "id": "src", "label": "Folders, one per line:", "value": str(Path.home())},
            {"kind": "select", "id": "schedule", "label": "When:", "value": "*-*-* 02:30:00",
             "options": [("Every night 02:30", "*-*-* 02:30:00"), ("Every 6 hours", "*-*-* 00/6:00:00"),
                         ("Only when I start it", "manual")]},
            {"kind": "input", "id": "keep", "label": "Keep daily/weekly/monthly (empty = the server prunes):",
             "value": "7/4/6"},
            self._adv_field("pbs", adv)]

        def validate(v: dict) -> str | None:
            if not re.match(r"^[A-Za-z0-9_.-]+$", v["name"].strip()):
                return "Name: letters, digits, - _ . only."
            if any(pbs_unit_base(j) == pbs_unit_base({"name": v["name"].strip()}) for j in self.state.get("pbs_jobs", [])):
                return "There's already a Proxmox job with that name — it would take the other one's script and password."
            if sources_problem(parse_source_lines(v["src"])):
                return sources_problem(parse_source_lines(v["src"]))
            if "@" not in v["repo"] or ":" not in v["repo"]:
                return "Repository looks like user@pbs@server:datastore."
            if not v["pw"]:
                return "The password (or token secret) is needed."
            if v["keep"].strip() and not re.match(r"^\d+/\d+/\d+$", v["keep"].strip()):
                return "Keep: three numbers like 7/4/6, or empty."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            SERVER_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
            os.chmod(SERVER_SECRETS_DIR, 0o700)
            pf = SERVER_SECRETS_DIR / f"pbs-{v['name'].strip()}.pass"
            put_file(pf, v["pw"])
            kd = [int(x) for x in v["keep"].split("/")] if v["keep"].strip() else []
            job = {"name": v["name"].strip(), "repository": v["repo"].strip(), "password_file": str(pf),
                   "fingerprint": v["fp"].strip(), "namespace": v["ns"].strip(),
                   "sources": parse_source_lines(v["src"]),
                   "schedule": v["schedule"],
                   "keep": dict(zip(("daily", "weekly", "monthly"), kd)) if kd else {}, **adv}
            own = pbs_own_id([*self.state.get("pbs_jobs", []), job], job)
            if own:
                job["backup_id"] = own
            ok, msg = install_pbs_job(job)
            self.state.setdefault("pbs_jobs", []).append(job)
            save_state(self.state)
            log_activity("Servers", f"Proxmox Backup Server job {job['name']}", msg)
            self._srv_show()
            self._result("📦 Proxmox Backup Server", ok, msg + f"\n\nScript: {SCRIPTS_DIR / (pbs_unit_base(job) + '.sh')}"
                         f"\nPassword: {pf} (private)")
        self.push_screen(FormModal("📦 New Proxmox Backup Server job", fields, "Save", "success", validate), go)

    def _srv_provider(self) -> None:
        keys = sorted(str(p)[:-4] for p in (Path.home() / ".ssh").glob("id_*.pub"))
        jobs = [("restic", j) for j in self.state.get("restic_jobs", [])] + \
            [("borg", j) for j in self.state.get("backup_jobs", []) if j.get("engine") == "borg"]
        fields = [
            {"kind": "select", "id": "pid", "label": "Provider:", "value": "hetzner",
             "options": [(p["title"], k) for k, p in BACKUP_PROVIDERS.items()]},
            {"kind": "input", "id": "user", "label": "Account / repository user:", "value": ""},
            {"kind": "input", "id": "host", "label": "Host (blank = <user>.<provider's domain>):", "value": ""},
            {"kind": "select", "id": "job", "label": "Add as a destination of:", "value": "",
             "options": [("(none — just show me the address)", "")] + [(f"{k}: {j['name']}", f"{k}:{j['name']}")
                                                                        for k, j in jobs]},
        ]

        def validate(v: dict) -> str | None:
            if not re.match(r"^[A-Za-z0-9_.-]+$", v["user"].strip()):
                return "The account name from your provider (letters, digits, - _ .)."
            if v["job"] and v["job"].startswith("restic:") and not BACKUP_PROVIDERS[v["pid"]]["restic"]:
                return f"{BACKUP_PROVIDERS[v['pid']]['title']} is for borg — pick a borg job (or none)."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            p = BACKUP_PROVIDERS[v["pid"]]
            user = v["user"].strip()
            host = v["host"].strip() or p["host_hint"].replace(p["user_hint"], user)
            name = socket.gethostname().split(".")[0]
            lines = [f"{p['title']} — {user}@{host}", ""]
            for tool in ("restic", "borg"):
                r = provider_repo(v["pid"], tool, user, host, name)
                if r:
                    lines.append(f"{tool:6} destination:  {r}")
            key = keys[0] if keys else "~/.ssh/id_ed25519"
            lines += ["", "Put your SSH key there (once):", "  " + p["key"].format(key=key, user=user, host=host),
                      "", p["note"]]
            if v["job"]:
                kind, jn = v["job"].split(":", 1)
                job = next(j for k, j in jobs if k == kind and j["name"] == jn)
                repo = provider_repo(v["pid"], kind, user, host, name)
                had, taken = place_users(self.state, job, repo)
                if taken and not had:
                    if "{name}" not in p[kind]:      # (one repository for each address: BorgBase)
                        self._result(f"🏢 {p['title']}", False, f"'{taken}' already backs up to {repo}, with its own "
                                     f"password. Make another repository at {p['title']} for '{jn}', and use its user and host.")
                        return
                    _n, repo, had = own_place(self.state, job, lambda n: provider_repo(v["pid"], kind, user, host, f"{name}-{n}"))
                    lines.append(f"\n'{taken}' already uses {name} there, with its own password, so '{jn}' gets a place of "
                                 f"its own:  {repo}")
                if had:
                    self._result(f"🏢 {p['title']}", False, f"'{jn}' already backs up to {repo}.")
                    return
                job.setdefault("extra_repos", []).append({
                    "repo": repo, "password_file": job.get("password_file", ""), "import_existing": False,
                    "tag": job["name"], "keep_daily": job.get("keep_daily", 7), "keep_weekly": job.get("keep_weekly", 4),
                    "keep_monthly": job.get("keep_monthly", 6), "keep_yearly": job.get("keep_yearly", 0)})
                ok, m2 = self._regenerate_job(kind, job)
                save_state(self.state)
                lines += ["", (f"✅ Added to '{jn}' — after the key is in place, its next run creates the repository "
                               "there." if ok or "timer" in m2 else f"⚠️ Couldn't rewrite '{jn}': {m2}")]
                log_activity("Servers", f"{p['title']} added to {jn}", repo)
            self._show_text(f"🏢 {p['title']}", "\n".join(lines))
        self.push_screen(FormModal("🏢 Backup provider (over SSH)", fields, "Next ›", "primary", validate), go)

    # ----- 🧹 clean uninstall -----
    def _uninstall(self) -> None:
        plan = uninstall_plan(self.state)
        n = len(plan["user_units"]) + len(plan["root_units"])
        fields = [
            {"kind": "note", "value": (f"Removes what backupmanager set up: {n} timers / services, "
                                       f"{len(plan['files']) + len(plan['root_files'])} scripts and unit files, "
                                       f"{len(plan['cron_user'])} cron line(s)"
                                       + (", the terminal autostart" if plan["autostart"] else "") + "." +
                                       ("\n\n[bold yellow]Also removed, for the whole computer:[/bold yellow]\n" +
                                        "\n".join(f"  • {k}" for k in plan.get("machine_wide") or [])
                                        if plan.get("machine_wide") else "") +
                                       "\n\n[bold]Left alone:[/bold]\n" + "\n".join(f"  • {k}" for k in plan["keep"]))},
            {"kind": "checkbox", "id": "cfg", "value": False,
             "label": f"Also delete the settings folder {CONFIG_DIR} — it holds the PASSWORD FILES of your "
                      "repositories (save them first, or your backups can't be opened)"},
            {"kind": "checkbox", "id": "app", "value": False, "label": f"Also delete the program ({running_script_path()})"},
        ]

        def go(v: dict | None) -> None:
            if not v:
                return
            sh = uninstall_script(plan, bool(v["cfg"]), bool(v["app"]), str(running_script_path()))
            # a new private file (a fixed name in /tmp could be put there first by another user)
            fd, name = tempfile.mkstemp(prefix="backupmanager-uninstall-", suffix=".sh")
            with os.fdopen(fd, "w") as fh:
                fh.write(sh)
            path = Path(name)
            path.chmod(0o700)

            def run() -> None:
                if v["cfg"]:
                    self.state["_uninstalled"] = True
                ok = self._run_terminal_steps([["bash", str(path)]], "🧹 Uninstalling backupmanager")
                if ok and (v["cfg"] or v["app"]):
                    self.exit()
                elif ok:
                    self._result("🧹 Uninstalled", True, "Everything backupmanager set up is removed; the settings "
                                 "are kept, so starting it again shows your jobs — saving one re-creates its files.")

            self.push_screen(ResticSnapshotsModal("🧹 The uninstall script (read it first)", sh),
                             lambda _r=None: self._confirm(
                                 "🧹 Uninstall backupmanager?", "Runs the script you just read. Timers stop, scripts "
                                 "and units are deleted. Your backups are not touched." +
                                 ("\n\n⚠️ The settings folder with your repository PASSWORD FILES is deleted too."
                                  if v["cfg"] else ""), "🧹 Uninstall", run, variant="error"))
        self.push_screen(FormModal("🧹 Clean uninstall", fields, "Show the script ›", "warning"), go)

    # ----- 🔄 Syncthing -----
    def _st_refresh(self) -> None:
        def w() -> None:
            st = syncthing_status()
            self.call_from_thread(self._st_show, st)
        self.run_worker(w, thread=True, group="syncthing", exclusive=True)

    def _st_show(self, st: dict) -> None:
        self.st_status = st
        try:
            lab = self.query_one("#st-summary", Label)
            t = self.query_one("#st-table", DataTable)
        except Exception:
            return
        probs = st.get("problems") or {}
        lab.update(("❌ Syncthing isn't installed — ▶ Install & Start" if not st["installed"] else
                    "⏸ Syncthing isn't running — ▶ Install & Start" if not st["running"] else
                    f"⚠️ {len(probs)} folder(s) have files that don't sync — Enter on the folder shows which and why · "
                    f"this device's ID: {st['id']}" if probs else
                    f"✅ Running · this device's ID: {st['id']}"))
        t.clear()
        names = {d["deviceID"]: d.get("name") or d["deviceID"][:7] for d in st["devices"]}
        self._st_rows = [("folder", f) for f in st["folders"]] + [("device", d) for d in st["devices"]]
        for f in st["folders"]:
            shared = [names.get(d.get("deviceID"), d.get("deviceID", "")[:7]) for d in f.get("devices") or []
                      if d.get("deviceID") != st["id"]]
            ver = (f.get("versioning") or {}).get("type") or "—"
            pr = probs.get(f["id"])
            t.add_row("⏸" if f.get("paused") else "⚠️" if pr else "📁",
                      (f.get("label") or f["id"]) + ((f" — {max(pr['pull_errors'], len(pr['errors']))} not synced"
                                                      if pr['pull_errors'] or pr['errors'] else " — stopped (error)")
                                                     if pr else ""), f.get("path", ""),
                      ", ".join(shared) or "(not shared yet)", ver)
        for d in st["devices"]:
            t.add_row("💻", d.get("name") or "", d["deviceID"], ", ".join(d.get("addresses") or []), "")
        if not t.row_count:
            t.add_row("", "Nothing shared yet", "", "", "")

    def _st_start(self) -> None:
        if not self.require_dep_ids(["syncthing"], "Syncthing"):
            return
        ok, out = run_systemctl_user("enable", "--now", "syncthing.service")
        self._result("🔄 Syncthing", ok, ("Syncthing runs now (and at every login) as your user. Its web page: "
                                         "http://127.0.0.1:8384 — from another computer: ssh -L 8384:127.0.0.1:8384 "
                                         "this-computer, then open that address." if ok else
                                         f"Couldn't start it: {out.strip()[-300:]}"))
        log_activity("Syncthing", "Syncthing started (user service)" if ok else "Syncthing failed to start", out)
        self._st_refresh()

    def _st_share(self) -> None:
        st = getattr(self, "st_status", None) or syncthing_status()
        if not st.get("running"):
            self._result("🔄 Syncthing", False, "Start Syncthing first (▶ Install & Start).")
            return
        devs = [("(a new device — paste its ID below)", "")] + [(d.get("name") or d["deviceID"][:7], d["deviceID"])
                                                                for d in st["devices"]]
        fields = [
            {"kind": "note", "value": f"This device's ID (give it to the other device):\n[bold]{st['id']}[/bold]"},
            {"kind": "input", "browse": "folder", "id": "path", "label": "Folder to keep in sync:", "value": str(Path.home() / "Sync")},
            {"kind": "input", "id": "label", "label": "Its name:", "value": "Sync"},
            {"kind": "select", "id": "dev", "label": "Share it with:", "value": devs[1][1] if len(devs) > 1 else "",
             "options": devs},
            {"kind": "input", "id": "newid", "label": "New device's ID (Actions › Show ID on that device):", "value": ""},
            {"kind": "input", "id": "newname", "label": "New device's name:", "value": ""},
            {"kind": "checkbox", "id": "ver", "value": True,
             "label": "Keep old versions of changed / deleted files (staggered versioning, .stversions) — a deletion "
                      "on one device can be undone"}]

        def validate(v: dict) -> str | None:
            if not v["path"].strip().startswith(("/", "~")):
                return "A full path, please."
            if not v["dev"] and not re.match(r"^[A-Z0-9]{7}(-[A-Z0-9]{7}){7}$", v["newid"].strip().upper()):
                return "Pick a device, or paste the new device's ID (8 groups of 7 characters)."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            path = os.path.expanduser(v["path"].strip())
            try:
                os.makedirs(path, exist_ok=True)
            except OSError as e:
                self._result("🔄 Syncthing", False, f"Can't make {path}: {e.strerror or e}. Nothing was shared.")
                return
            fid = re.sub(r"[^a-z0-9-]", "-", (v["label"].strip() or Path(path).name).lower())[:40] + "-" + \
                secrets.token_hex(2)
            dev = v["dev"] or v["newid"].strip().upper()
            cmds = []
            if not v["dev"]:
                cmds.append(["config", "devices", "add", "--device-id", dev, "--name",
                             v["newname"].strip() or dev[:7]])
            cmds += [["config", "folders", "add", "--id", fid, "--label", v["label"].strip() or fid, "--path", path],
                     ["config", "folders", fid, "devices", "add", "--device-id", dev]]
            if v["ver"]:
                cmds.append(["config", "folders", fid, "versioning", "type", "set", "staggered"])
            errs = []
            for c in cmds:
                rc, out = syncthing_cli(*c)
                if rc != 0:
                    errs.append(f"syncthing cli {' '.join(c[:4])}…: {out.strip()[-200:]}")
            log_activity("Syncthing", f"Shared {path} with {dev[:7]}", "\n".join(errs))
            self._result("🔄 Syncthing", not errs, ("\n".join(errs) if errs else
                         f"{path} is shared. On the other device accept this device and the folder (its web page "
                         "shows a prompt). Nothing is copied until it does."))
            self._st_refresh()
        self.push_screen(FormModal("🔄 Share a folder", fields, "Share", "success", validate), go)

    # ----- 📤 copy a job to another computer -----
    def _job_export(self, kind: str, job: dict) -> None:
        hosts = [h for h in self.state.get("ssh_hosts", []) if h.get("key_file")]
        fields = [
            {"kind": "note", "value": "Writes this job's settings to a small file — to read, or to set the same job up "
                                      "by hand on another computer (its folders, where it goes, how often, what it "
                                      "keeps). No passwords are written into it. (Importing job files was removed: a "
                                      "file from elsewhere could make this computer run what it says.)"},
            {"kind": "select", "id": "to", "label": "Send it:", "value": "",
             "options": [("Just save it here (in my home folder)", "")] +
                        [(f"To {h['user']}@{h['host']} (its home folder, over SSH)", str(i)) for i, h in enumerate(hosts)]}]

        def go(v: dict | None) -> None:
            if not v:
                return
            b = export_job_bundle(kind, job, False)
            name = job.get("name") or job.get("id")
            f = Path.home() / f"backupmanager-job-{name}.json"
            fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as fh:
                json.dump(b, fh, indent=2)
            msg = f"Saved: {f}"
            if v["to"]:
                h = hosts[int(v["to"])]
                rc, out = _run_quiet(["scp", "-q", "-i", os.path.expanduser(h["key_file"]), "-P",
                                      str(h.get("port") or 22), str(f), f"{h['user']}@{h['host']}:"], timeout=60)
                msg += (f"\nCopied to {h['host']}: ~/{f.name}" if rc == 0 else f"\n⚠️ Copying failed: {out.strip()[-200:]}")
            log_activity("Copy job", f"Exported {job_title(kind, job)}", msg)
            self._result("📤 Copy a job", True, msg + "\n\nOn the other computer, set the job up with these settings "
                         "(🚀 Set Up a Backup, or the job's own page).")
        self.push_screen(FormModal(f"📤 Copy '{job.get('name') or job.get('id')}' to another computer", fields,
                                   "Export", "primary"), go)

    # ----- 🔑 printable password page -----
    def _password_page(self) -> None:
        def make() -> None:
            if self.state.get("backrest_jobs"):
                self._prime_sudo()
            rows = password_sheet(self.state)
            if not rows:
                self._result("🔑 Password page", False, "No passwords to put on it — no backup jobs yet.")
                return
            f = Path.home() / f"backupmanager-passwords-{time.strftime('%Y-%m-%d')}.html"
            fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(password_sheet_html(rows))
            log_activity("Recovery", "Password page made (for printing)", str(f))
            self.state["pw_page_made"] = time.time()
            save_state(self.state)
            opened = False
            if graphical_session() and shutil.which("xdg-open"):
                try:
                    subprocess.Popen(["xdg-open", str(f)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
                    opened = True
                except OSError:
                    pass

            def shred() -> None:
                subprocess.run(["shred", "-u", str(f)], capture_output=True) if shutil.which("shred") else f.unlink()
                if f.exists():
                    f.unlink()
                self.set_status(f"🗑 {f.name} is deleted.")
            self._menu_fns(f"🔑 {len(rows)} password(s) are in {f} (only you can read it)." +
                           ("\nIt's open in your browser — print it (Ctrl+P)." if opened else
                            "\nOpen it in a browser and print it."), [
                               ("🗑 I've printed it — delete the file now", shred),
                               ("Keep it for now (delete it yourself later)", lambda: None)])
        self._confirm("🔑 Print your backup passwords?", "Writes every repository password, server login and "
                      "encrypted-remote password backupmanager knows into one page for printing — the other half "
                      "of the disaster-recovery sheet. Keep the printout away from the computer; the file is "
                      "deleted when you say so.", "Make the page", make, variant="warning")

    # ----- ✂️ split a merged job apart again -----
    def _split_job(self, kind: str, job: dict) -> None:
        if kind == "backrest":
            members = job.get("merged_plans") or []
            opts = [(f"{m['plan_id']} → {_no_login(m['uri'])}", (lambda m=m: self._split_br([m]))) for m in members]
            if len(members) > 1:
                opts.append(("All of them — every plan on its own again", lambda: self._split_br(list(members))))
            self._menu_fns(f"✂️ Split '{job['plan_id']}' — which destination becomes its own plan again?", opts)
            return
        reps = restic_repos(job)
        opts = [(f"{r['repo']}" + (f"  (was '{r['merged_from']}')" if r.get("merged_from") else ""),
                 (lambda i=i: self._split_restic(job, [i]))) for i, r in enumerate(reps[1:], 2)]
        if len(reps) > 2:
            opts.append(("All of them — one job per destination", lambda: self._split_restic(
                job, list(range(2, len(reps) + 1)))))
        self._menu_fns(f"✂️ Split '{job['name']}' — which destination becomes its own job again?", opts)

    def _split_restic(self, job: dict, idxs: list[int]) -> None:
        note = split_notes(job, [r for i, r in enumerate(restic_repos(job), 1) if i in idxs])
        note = "\n\n" + note if note else ""

        def go() -> None:
            made = []
            for i in sorted(idxs, reverse=True):      # from the back, so the numbers stay right
                try:
                    new = split_restic_dest(job, i, self.state)
                except OSError as e:
                    made.append(f"❌ {restic_repos(job)[i - 1]['repo']} stays in '{job['name']}': the notes about its backups that are kept "
                                f"couldn't go along ({e.strerror or e})")
                    continue
                ok, msg = write_whole_job("restic", new, self.state)      # (its limits too: they were shown and didn't apply)
                made.append(("✅ " if ok or "timer" in msg else "⚠️ ") + f"'{new['name']}' → {new['repo']}" +
                            ("" if ok else f" ({msg[:120]})"))
            ok, msg = generate_restic_backup_files(job, self.state)
            save_state(self.state)
            log_activity("Merge", f"Split {len(idxs)} destination(s) off '{job['name']}'", "\n".join(made))
            self.refresh_all()
            self._result("✂️ Split", not any(m.startswith("❌") for m in made), "\n".join(made) + f"\n\n'{job['name']}' keeps {restic_repos(job)[0]['repo']}"
                         + ("" if ok or "timer" in msg else f"\n⚠️ {msg}") + "\n\nEach job has the same folders, "
                         "schedule and excludes; every repository keeps its history." + note)
        self._confirm("✂️ Split it?", f"{len(idxs)} destination(s) of '{job['name']}' become separate jobs again "
                      "(same folders, schedule and excludes, their own retention and password). No backup is "
                      "touched." + note, "✂️ Split", go, variant="primary")

    def _split_br(self, members: list[dict]) -> None:
        def go() -> None:
            if not self._prime_sudo():
                return
            leader = next((j for j in self.state.get("backrest_jobs", []) if any(
                m is x for x in j.get("merged_plans") or [] for m in members)), None)
            if leader:
                self._br_ask_places(members, lambda: split(leader))

        def split(leader: dict) -> None:
            res = []
            for m in members:
                leader["merged_plans"] = [x for x in leader["merged_plans"] if x is not m]
                if leader.get("added_paths"):   # (➕ added folders: it keeps them, as ITS added folders — still editable)
                    m["added_paths"] = [x for x in leader["added_paths"] if x in (m.get("paths") or [])]
                    if not m["added_paths"]:
                        m.pop("added_paths")
                if m.pop("disabled", None):   # (a plan of its own has its timer: switched off, every run would fail)
                    res.append(f"▶ {m['plan_id']} was switched off as a destination: it backs up again now")
                self.state["backrest_jobs"].append(m)
                left = br_notes_hand_over(leader, m)
                if left:
                    res.append(f"⚠️ {m['plan_id']}: {left}")
                ok, msg = install_br_job(m, None)
                # (its own repository check comes back too — the merge had taken its timer away)
                if ok and (m.get("check") or {}).get("enabled"):
                    cok, cmsg, _sc = install_check("backrest", m, self.state)
                    msg = (msg + " " if msg else "") + f"Repository check: {cmsg}"
                    if not cok:
                        ok = False
                res.append(("✅ " if ok else "❌ ") + f"{m['plan_id']} → {_no_login(m['uri'])}" + (f" — {msg}" if msg and ok else
                                                                                       "" if ok else f": {msg}"))
            if not leader["merged_plans"] and leader.pop("disabled", None):
                res.append(f"▶ {leader['plan_id']} was switched off as a destination: it backs up again now")
            ok, msg = install_br_job(leader, None)
            res.append(("✅ " if ok else "❌ ") + f"{leader['plan_id']} keeps {_no_login(leader['uri'])}" + ("" if ok else f": {msg}"))
            save_state(self.state)
            log_activity("Merge", f"Split {len(members)} plan(s) off '{leader['plan_id']}'", "\n".join(res))
            self.refresh_all()
            steps = "" if not leader.get("pre_steps") else ("\n\nThe pre-backup steps stay on "
                                                            f"'{leader['plan_id']}' — if a split-off plan needs them too "
                                                            "(a database dump, pausing an app), add them to it.")
            self._result("✂️ Split", not any(r.startswith("❌") for r in res), "\n".join(res) + "\n\nEach plan runs on "
                         "its own schedule again, exactly as before the merge." + steps)
        lead = next((j for j in self.state.get("backrest_jobs", []) if any(
            m is x for x in j.get("merged_plans") or [] for m in members)), {})
        off = [m["plan_id"] for m in members if m.get("disabled")]
        if lead.get("disabled") and len(members) == len(lead.get("merged_plans") or []):
            off.append(lead["plan_id"])
        self._confirm("✂️ Split it?", f"{len(members)} plan(s) become separate again — with their own schedule, "
                      "timer and script, exactly as before they were merged. No backup is touched." +
                      (f"\n\n{', '.join(off)}: switched off now, backs up again after the split. To keep it paused, turn "
                       "its timer off then (✏️ Edit)." if off else ""), "✂️ Split", go,
                      variant="primary")

    # ----- 🗄 repositories: one row each, with what keeps it healthy -----
    def _repo_list(self) -> list[dict]:
        rows: dict[str, dict] = {}
        for j in self.state.get("restic_jobs", []):
            for i, r in enumerate(restic_repos(j), 1):
                e = rows.setdefault(r["repo"], {"repo": r["repo"], "used": [], "root": False, "notes": set(),
                                                "ctx": self._restic_ctx_for_job(j, i), "job": ("restic", j)})
                e["used"].append(j["name"] + (f" (destination {i})" if i > 1 else ""))
                if r.get("append_only"):
                    e["notes"].add("append-only")
                if r.get("env_file"):
                    e["notes"].add("login file")
        for j in self.state.get("backrest_jobs", []):
            for n, d in enumerate(br_dests(j), 1):
                e = rows.setdefault(d["uri"], {"repo": d["uri"], "used": [], "root": True, "notes": set(),
                                               "ctx": self._restic_ctx_for_br(d), "job": ("backrest", j)})
                e["used"].append(f"{d['plan_id']} ⟵ Backrest" + (f" (merged into {j['plan_id']})" if n > 1 else ""))
                e["root"] = True
        return list(rows.values())

    def _repos_show(self) -> None:
        self.repo_rows = self._repo_list()
        try:
            t = self.query_one("#restic-repos-table", DataTable)
        except Exception:
            return
        t.clear()
        for e in self.repo_rows:
            kind, j = e["job"]
            last = last_check_result(kind, j) or "never"
            t.add_row(e["repo"], ", ".join(e["used"])[:70], "root" if e["root"] else "you", last[:40],
                      ", ".join(sorted(e["notes"])) or "")
        if not self.repo_rows:
            t.add_row("No repositories yet", "", "", "", "")

    def _repos_row_menu(self) -> list:
        e = self._table_row("restic-repos-table", getattr(self, "repo_rows", []))
        if not e:
            return []
        ctx = e["ctx"]
        new_enough = restic_version() >= (0, 16, 0)
        safe = [
            ("📸 Browse its snapshots", lambda: self._open_snapshot_browser(ctx)),
            ("🩺 Check the structure (quick)", lambda: self._repo_act(e, "check", ["check"])),
            ("🔬 Check + read 5% of the data", lambda: self._repo_act(e, "check", ["check", "--read-data-subset=5%"])),
            ("🔬 Check + read ALL the data (slow, downloads everything)",
             lambda: self._repo_act(e, "check", ["check", "--read-data"])),
            ("📊 Statistics (size, files, compression)", lambda: self._repo_act(
                e, "stats", ["stats", "--mode", "raw-data"], ["stats"])),
            ("🔒 Show its locks", lambda: self._repo_act(e, "locks", ["list", "locks"])),
            ("🔓 Remove stale locks (safe: only ones whose process is gone)",
             lambda: self._repo_act(e, "unlock", ["unlock"], write=True)),
            ("🧹 Prune now (frees space of snapshots already forgotten)",
             lambda: self._repo_act(e, "prune", ["prune"], write=True)),
            # (restic before 0.16, Debian 12's: "rebuild-index", and no repairing of snapshots yet)
            ("🔧 Rebuild the index (fixes 'pack not found in index')",
             lambda: self._repo_act(e, "repair", ["repair", "index"] if new_enough else ["rebuild-index"], ["check"],
                                    write=True)),
            *([("🩹 Repair damaged snapshots (removes what can't be read)…", lambda: self._confirm(
                "🩹 Repair damaged snapshots?", "restic rewrites snapshots that reference missing data and FORGETS the "
                "ones that can't be repaired — that data is gone for good. Only do this after a check reports missing "
                "or damaged data and rebuilding the index didn't help.", "Repair them",
                lambda: self._repo_act(e, "repair", ["repair", "snapshots", "--forget"], ["check"], write=True),
                variant="error"))] if new_enough else []),
            ("🔑 Password & keys…", lambda: self._restic_key_dialog(
                _no_login(e["repo"]), [{"label": _no_login(e["repo"]), "repo": e["repo"], "pass_file": ctx["pass_file"], "sudo": ctx["sudo"],
                                        "env": ctx.get("env", {}), "flags": ctx.get("flags"), "br_job": ctx.get("br_job")}]))]
        return safe

    def _repo_act(self, e: dict, what: str, args: list[str], then: list[str] | None = None, write: bool = False) -> None:
        ctx = e["ctx"]
        if ctx["sudo"] and not self._prime_sudo():
            return

        def run() -> None:
            steps = [restic_ctx_cmd(ctx, *args)] + ([restic_ctx_cmd(ctx, *then)] if then else [])
            ok = self._run_terminal_steps(steps, f"🗄 {e['repo']} — restic {' '.join(args)}")
            log_activity("Repository", f"{' '.join(args)} on {e['repo']}", "ok" if ok else "failed")
            self.set_status(("✅ " if ok else "❌ ") + f"restic {' '.join(args)} on {e['repo']}")
            self._repos_show()
        if not write:
            run()
            return
        busy = repo_activity(self.state, {e["repo"]})
        if busy:
            self._menu_fns(f"⛔ {e['repo']} is in use right now:\n{busy_text(busy)}\n\nRunning '{' '.join(args)}' now "
                           "would only wait for — or fail on — its lock.", [
                               ("▶ Run it anyway", run), ("✖ Not now", lambda: None)])
            return
        run()

