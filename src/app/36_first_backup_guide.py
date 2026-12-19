    # ----- 🚀 first-backup guide: which tool → what → where → set that place up → how often → password → summary
    # (the tool first — the owner, 2026-12-14: each tool is a choice to turn on, and the guide is then that tool's
    # own: only the places it can use, no "which tool?" in the middle) -----
    # (each step: ❓ Explain opens a short explanation (FB_LEARN), ‹ Back goes one step back; nothing is made until
    # the summary's "Create it")
    def _firstrun_guide(self, preset: dict | None = None) -> None:
        """preset (from a plugin, e.g. Immich): what to back up and the steps before each backup are decided —
        the guide starts at "where" (step 1 is shown as decided)."""
        self._fb = {"host": socket.gethostname().split(".")[0] or "this-computer", "preset": preset}
        if preset:      # (a plugin's preset: restic — its left-out folders are full paths, which restic takes)
            self._fb.update(sources=list(preset["sources"]), home_all=False, engine="restic", tool_fixed=True)
            self._fb_where()
            return
        self._fb_tool()

    # 1. which tool — each is a choice to turn on (restic always is)
    def _fb_tool(self) -> None:
        on = set(self.state.get("plugins_enabled") or [])
        opts = [(FB_ENGINE_LABEL["restic"], "restic")] + [
            (FB_ENGINE_LABEL[e] + ("" if e in on else "  — its plugin is turned on when the job is made"), e)
            for e in MORE_ENGINES]
        fields = [{"kind": "select", "id": "engine", "label": "Which tool should make your backup?", "options": opts,
                   "value": self._fb.get("engine") or "restic"},
                  {"kind": "text", "value": "Restic is the one this app is built around: encrypted, only changes are "
                                            "stored, and it works with every kind of place — a drive, another "
                                            "computer, any cloud. Not sure? Take it.\n\nBorg, Kopia and plain tar "
                                            "archives are here for people who already use them. Every one of them "
                                            "keeps several versions, runs on a schedule, and can be restored without "
                                            "this app."}]

        def ok(v: dict) -> None:
            eng = v["engine"]
            if (self._fb.get("dest") or {}).get("kind") not in {k for k, v in FB_ENGINE_FOR.items() if eng in v}:
                self._fb.pop("dest", None)          # (only a place this tool can't use is forgotten: answers kept)
            self._fb["engine"] = eng          # (its plugin is turned on when the job is made — nothing before that)
            gone = [n for n in {"restic": ["restic"], "borg": ["borg"], "kopia": ["kopia"],
                                "tar": ["tar", "zstd"]}[eng] if not shutil.which(n)]
            if not gone:
                self._fb_what()
                return

            def again() -> None:
                still = [n for n in gone if not shutil.which(n)]
                if still:
                    self.notify(f"Still not installed: {', '.join(still)}.", timeout=6)
                    self._fb_tool()
                else:
                    self._fb_what()

            def install() -> None:
                self._menu_fns(f"📦 Installing {', '.join(gone)} — when it's done:", [
                    ("▶ Go on — it's installed now", again), ("‹ Back — choose another tool", self._fb_tool)])
                self.check_utility_dependencies(force_prompt=True, dep_ids_override=gone,
                                                label_override=f"the first-backup guide ({eng})")
            self._menu_fns(f"📦 {eng} needs {', '.join(gone)} — install it, then go on (nothing is lost)", [
                ("📦 Install it now", install), ("▶ Go on — it's installed now", again),
                ("‹ Back — choose another tool", self._fb_tool)])
        self._fb_form(1, "Which tool?", fields, ok, "engine")

    def _fb_form(self, step: int, title: str, fields: list[dict], on_ok, learn: str, back=None,
                 confirm: str = "Next ›", validate=None, variant: str = "primary") -> None:
        """One step of the guide: its fields, then ❓ Explain and ‹ Back."""
        head = [{"kind": "note", "value": f"[dim]Step {step} of 7[/dim]"}]
        tail = []
        if back:
            tail.append({"kind": "button", "id": "fb-back", "label": "‹ Back", "footer": True,
                         "on_press": lambda m: m.dismiss({"__back": True})})
        tail.append({"kind": "button", "id": "fb-learn", "label": "❓ Explain", "footer": True,
                     "on_press": lambda m: self._show_text("❓ " + title, FB_LEARN[learn])})

        def done(v: dict | None) -> None:
            if v is None:
                have = {r["name"].rstrip(":") for r in get_rclone_remotes_detailed()}
                made = sorted({m for m in (self._fb.get("made") or {}).values() if m in have})
                self.set_status("🚀 First backup: stopped — no job was made." + (
                    f" The remote(s) {', '.join(made)} it set up are kept in ☁️ Remotes (remove them there if you "
                    "don't need them)." if made else ""))
            elif v.get("__back"):
                back()
            else:
                on_ok(v)
        self.push_screen(FormModal(f"🚀 {title}", head + fields + tail, confirm, variant, validate, esc_asks=True), done)

    # 1. what
    def _fb_what(self) -> None:
        home = Path.home()
        named = [n for n in ("Documents", "Pictures", "Desktop", "Music", "Videos") if (home / n).is_dir()]
        prev = self._fb.get("what") or {}
        fields = [
            {"kind": "select", "id": "what_kind", "label": "What kind of thing?", "value": prev.get("what_kind", "files"),
             "options": [("📁 Files and folders (choose them below)", "files"),
                         ("🐳 An app running in Docker / Podman (a compose stack) — its folders and database", "app"),
                         ("🗄️ A database in a container (PostgreSQL, MySQL / MariaDB) — dumped before each backup",
                          "db"),
                         ("💻 A virtual machine — its disks, kept still while they're copied", "vm")]},
            {"kind": "checkbox", "id": "home_all", "label": f"🏠 My whole home folder ({home}) — caches and the "
                                                             "trash are skipped (recommended)",
             "value": prev.get("home_all", True)},
            {"kind": "note", "value": "…or untick it and pick the folders you want from it:"},
            *[{"kind": "checkbox", "id": f"d_{n}", "label": f"   {n}", "value": prev.get(f"d_{n}", False)}
              for n in named],
            {"kind": "input", "browse": "folder", "id": "more",
             "label": "You can also choose another folder here (📂 Browse) — it's added to what you picked above, or "
                      "backed up on its own if you untick everything above (optional):",
             "value": prev.get("more", "")},
        ]

        def validate(v: dict) -> str | None:
            if v.get("what_kind", "files") != "files":
                return None
            more = os.path.expanduser(v["more"].strip())
            look = path_look(more) if more.startswith("/") else ""
            if more and look == "?":
                return cant_look_text(more) + "."
            if more and look != "dir":
                return "That other folder doesn't exist (type its full path, or 📂 Browse)."
            if not v["home_all"] and not more and not any(v.get(f"d_{n}") for n in named):
                return "Choose at least one thing to back up."
            return None

        def ok(v: dict) -> None:
            self._fb["what"] = v
            kind = v.get("what_kind", "files")
            self._fb.pop("preset", None)
            if kind != "files":        # (an app, a database or a VM: its own short step, then "where")
                self._fb_kind_find(kind)
                return
            more = os.path.expanduser(v["more"].strip()).rstrip("/")
            if v["home_all"]:
                srcs = [str(home)] + ([more] if more and not more.startswith(str(home) + "/") else [])
            else:
                srcs = [str(home / n) for n in named if v.get(f"d_{n}")] + ([more] if more else [])
            self._fb["sources"] = list(dict.fromkeys(srcs))
            self._fb["home_all"] = bool(v["home_all"])
            self._fb_where()
        self._fb_form(2, "What should be backed up?", fields, ok, "what", validate=validate,
                      back=None if self._fb.get("tool_fixed") else self._fb_tool)

    # 2b. an app, a database or a virtual machine: found here, picked, made into the guide's preset (like a plugin's)
    @work(thread=True, exclusive=True, group="fb-kind")
    def _fb_kind_find(self, kind: str) -> None:
        self.call_from_thread(self.set_status, "🔍 Looking for " + {"app": "compose apps", "db": "databases",
                                                                   "vm": "virtual machines"}[kind] + "…")
        err = ""
        try:
            if kind == "app":
                found = dr_host_stacks()
                if found is None:
                    found, err = [], "⚠️ Docker / Podman couldn't list its compose apps, so this isn't sure. Try again in a moment."
            elif kind == "db":
                res = detect_databases([])
                found, err = res.get("dbs", []), "\n".join(res.get("notes", []))
            else:
                found = vm_rows(self.state)
        except Exception as e:  # noqa: BLE001
            found, err = [], str(e)
        self.call_from_thread(self._fb_kind_pick, kind, found, err)

    def _fb_kind_pick(self, kind: str, found: list, err: str = "") -> None:
        self.set_status("")
        if not found:
            what = {"app": "No compose apps are running here (Docker / Podman compose — or not without a password).",
                    "db": "No PostgreSQL or MySQL / MariaDB container is running here.",
                    "vm": "No virtual machines were found (libvirt)."}[kind]
            self._menu_fns(f"🔍 {what}" + (f"\n\n{err}" if err else ""), [
                ("‹ Back — choose what to back up", self._fb_what)])
            return
        if kind == "app":
            opts = [(f"{x['name']}  ({x['dir']})", x["name"]) for x in found]
            title, label = "Which app?", "Its compose folder, the data folders its containers use, and its database:"
        elif kind == "db":
            opts = [(f"{x['name']}  ({x['kind']}, {x['image']})", x["name"]) for x in found]
            title, label = "Which database?", "Dumped before each backup (a copy that restores — not its live files):"
        else:
            opts = [(f"{x['name']}  ({x.get('state', '')})", x["name"]) for x in found]
            title, label = "Which virtual machine?", "Its disks and definition:"
        fields = [{"kind": "select", "id": "pick", "label": label, "options": opts, "value": opts[0][1]}]
        if kind == "vm":
            fields.append({"kind": "select", "id": "mode", "label": "How to keep it still while it's copied:",
                           "value": "snapshot", "options": [
                               ("📸 Live snapshot — keeps running; the backup reads the frozen disks", "snapshot"),
                               ("⏸ Pause it during the backup (seconds to minutes of standstill)", "pause"),
                               ("⏹ Shut it down during the backup (the safest copy; started again after)",
                                "shutdown")]})

        def ok(v: dict) -> None:
            item = next(x for x in found if x["name"] == v["pick"])
            self._fb_kind_build(kind, item, v.get("mode", "snapshot"))
        self._fb_form(2, title, fields, ok, "what", back=self._fb_what)

    @work(thread=True, exclusive=True, group="fb-kind")
    def _fb_kind_build(self, kind: str, item: dict, mode: str = "snapshot", extra: list | None = None,
                       info: dict | None = None) -> None:
        try:
            if kind == "app" and info is None:     # (first: which of its data folders — your choice)
                info = app_folders(item)
                if info["extra"] and container_cli_plain():
                    self.call_from_thread(self._fb_app_folders, item, info)
                    return
            preset, problem = fb_kind_preset(kind, item, mode, extra, info)
        except Exception as e:  # noqa: BLE001
            preset, problem = None, str(e)
        self.call_from_thread(self._fb_kind_ready, preset, problem)

    def _fb_app_folders(self, item: dict, info: dict) -> None:
        """An app's data folders outside its compose folder: ticked by you (a media library can be terabytes)."""
        fields = [{"kind": "note", "value": f"Its compose folder ({info['dir']}) is backed up. Its containers also "
                                            "keep data here — tick what this backup should hold (a big media "
                                            "library may belong in a backup of its own):"}]
        fields += [{"kind": "checkbox", "id": f"x{i}", "label": d, "value": True} for i, d in enumerate(info["extra"])]
        if info["refused"]:
            fields.append({"kind": "note", "value": "[dim]Not offered (whole-system folders a container mounts): "
                                                    + ", ".join(info["refused"]) + "[/dim]"})

        def ok(v: dict) -> None:
            self._fb_kind_build("app", item, extra=[d for i, d in enumerate(info["extra"]) if v.get(f"x{i}")],
                                info=info)
        self._fb_form(2, f"{item['name']}: its data folders", fields, ok, "what", back=self._fb_what)

    def _fb_kind_ready(self, preset: dict | None, problem: str) -> None:
        if not preset:
            self._menu_fns(f"⚠️ {problem}", [("‹ Back — choose what to back up", self._fb_what)])
            return
        self._fb.update(preset=preset, sources=list(preset["sources"]), home_all=False)
        self._fb_where()

    # 3. where
    def _fb_where(self) -> None:
        eng = self._fb.get("engine") or "restic"
        dests = [x for x in FB_DESTS if eng in FB_ENGINE_FOR.get(x[0], ["restic"])]
        opts = [(f"{label}", kid) for kid, label, _hint in dests] + \
            [("♻ A backup I already have (find it and use it again)", "reconnect")]
        hints = "\n".join(f"{label}: {hint}" for _k, label, hint in dests)
        if len(dests) < len(FB_DESTS):
            hints += f"\n\n[dim]{eng.capitalize()} can't store in cloud storage — restic can (step 1).[/dim]"
        fields = [{"kind": "select", "id": "kind", "label": "Choose one:", "options": opts,
                   "value": self._fb.get("dest_kind") if self._fb.get("dest_kind") in {d[0] for d in dests}
                   else "drive"},
                  {"kind": "text", "value": hints}]

        def ok(v: dict) -> None:
            self._fb["dest_kind"] = v["kind"]
            if v["kind"] == "reconnect":
                self._switch_to_view("view-discover")
                self._result("♻ A backup you already have", True, "Pick where it is here, then 🔎 Scan: backups "
                             "found there can be imported as jobs (they carry on where they left off, with the same "
                             "password).")
                return
            {"drive": self._fb_drive, "folder": self._fb_folder, "ssh": self._fb_ssh, "b2": self._fb_b2,
             "s3": self._fb_s3, "consumer": self._fb_consumer, "remote": self._fb_remote}[v["kind"]]()
        if self._fb.get("preset"):   # (what is decided by the plugin: said here)
            fields.insert(0, {"kind": "note", "value": f"[b]{self._fb['preset']['title']}:[/b] "
                                                      f"{self._fb['preset'].get('note', '')}"})
        self._fb_form(3, "Where should the backup go?", fields, ok, "where",
                      back=None if self._fb.get("tool_fixed") else self._fb_what)

    def _fb_inside_sources(self, path: str) -> bool:
        p = os.path.realpath(os.path.expanduser(path))
        return any(p == os.path.realpath(s) or p.startswith(os.path.realpath(s).rstrip("/") + "/")
                   for s in self._fb.get("sources", []))

    # 3. the place: a drive
    @work(thread=True, exclusive=True, group="fb-drives")
    def _fb_drive(self) -> None:
        devs, _e = list_block_devices()
        drives = []
        for d in devs:
            for mp in d.get("mounts") or []:
                if mp.startswith(("/media/", "/run/media/", "/mnt/")) or \
                        (d.get("removable") and mp not in ("/", "/boot", "/home", "[SWAP]")):
                    free = fb_free_space(mp)
                    drives.append((f"💾 {mp} — {human_size(free) + ' free' if free is not None else 'free space unknown'}"
                                   f" ({human_size(int(d.get('size') or 0))} drive)", mp))
        self.call_from_thread(self._fb_drive_form, list(dict.fromkeys(drives)))

    def _fb_drive_form(self, drives: list[tuple[str, str]]) -> None:
        if not drives:
            self._menu_fns("💾 No USB or external drive found", [
                ("🔄 I plugged it in — look again", self._fb_drive),
                ("📂 Choose the folder myself", lambda: self._fb_folder(drive=True)),
                ("‹ Back", self._fb_where)])
            return
        prev = self._fb.get("dest") if (self._fb.get("dest") or {}).get("kind") == "drive" else {}
        fields = [{"kind": "select", "id": "mp", "label": "Which drive?", "options": drives,
                   "value": prev.get("mp") or drives[0][1]},
                  {"kind": "input", "browse": "folder", "id": "path",
                   "label": "Folder on it (made if missing; the backup gets its own folder inside):",
                   "value": prev.get("path", ""), "placeholder": "(the drive's 'backups' folder)"}]

        def validate(v: dict) -> str | None:
            path = os.path.expanduser(v["path"].strip()) or os.path.join(v["mp"], "backups")
            if not path.startswith("/"):
                return "Type a full path, or 📂 Browse."
            if self._fb_inside_sources(path):
                return "The backup can't go inside a folder it backs up — pick another place."
            return None

        def ok(v: dict) -> None:
            path = os.path.expanduser(v["path"].strip()) or os.path.join(v["mp"], "backups")
            on_it = path == v["mp"] or path.startswith(v["mp"].rstrip("/") + "/")
            self._fb["dest"] = {"kind": "drive", "mp": v["mp"], "path": path,
                                "label": f"the drive at {v['mp']}" if on_it else path}
            self._fb_engine()
        self._fb_form(4, "Which drive?", fields, ok, "drive", back=self._fb_where, validate=validate)

    # 3. the place: a folder on this computer
    def _fb_folder(self, drive: bool = False) -> None:
        prev = self._fb.get("dest") if (self._fb.get("dest") or {}).get("kind") in ("folder", "drive") else {}
        fields = ([] if drive else [{"kind": "note", "value": "[yellow]On this same computer: it protects against "
                                                              "mistakes, not against this disk failing.[/yellow]"}]) + \
            [{"kind": "input", "browse": "folder", "id": "path", "label": "Folder (made if missing):",
              "value": prev.get("path", ""), "placeholder": "/mnt/backup"}]

        def validate(v: dict) -> str | None:
            p = os.path.expanduser(v["path"].strip())
            if not p.startswith("/"):
                return "Type a full path (e.g. /mnt/backup), or 📂 Browse."
            if self._fb_inside_sources(p):
                return "The backup can't go inside a folder it backs up — pick another place."
            return None

        def ok(v: dict) -> None:
            p = os.path.expanduser(v["path"].strip()).rstrip("/")
            self._fb["dest"] = {"kind": "drive" if drive else "folder", "path": p, "label": p}
            self._fb_engine()
        self._fb_form(4, "Which folder?", fields, ok, "drive" if drive else "folder", back=self._fb_where,
                      validate=validate)

    # 3. the place: another computer over SSH
    def _fb_ssh(self) -> None:
        prev = self._fb.get("dest") if (self._fb.get("dest") or {}).get("kind") == "ssh" else {}
        # (BorgBase isn't here: borg only, and its keys are added on its web page — the Borg page sets it up)
        provs = [("My own computer, server or NAS", "own")] + [(p["title"], pid) for pid, p in BACKUP_PROVIDERS.items()
                                                                if pid != "borgbase"]
        fill = {pid: {"port": str(p["port"])} for pid, p in BACKUP_PROVIDERS.items()}
        fill["own"] = {"port": "22"}
        fields = [
            {"kind": "select", "id": "prov", "label": "Which?", "options": provs, "value": prev.get("prov", "own"),
             **({} if prev else {"fill": fill})},
            {"kind": "input", "id": "host", "label": "Its address (name or IP):", "value": prev.get("host", ""),
             "placeholder": "nas.local   or   192.168.1.20   or   zh1234.rsync.net"},
            {"kind": "input", "id": "user", "label": "Your user name there:", "value": prev.get("user", "")},
            {"kind": "input", "id": "port", "label": "SSH port:", "value": prev.get("port", "22")},
            {"kind": "input", "id": "path", "label": "Folder there (in that user's home, or a full path like "
                                                     "/volume1/backups; made if missing):",
             "value": prev.get("path", "backups")},
        ]

        def validate(v: dict) -> str | None:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", v["host"].strip() or ""):
                return "Type the other computer's name or IPv4 address (letters, digits, . and -)."
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", v["user"].strip() or ""):
                return "Type your user name there (letters, digits, . _ -)."
            if not v["port"].strip().isdecimal():
                return "The port is a number (usually 22)."
            if not re.fullmatch(r"[A-Za-z0-9._/-]*", v["path"].strip()) or \
                    any(p in (".", "..") for p in v["path"].strip().split("/")):
                return "The folder can have letters, digits and . _ - / only."
            return None

        def ok(v: dict) -> None:
            self._fb["dest"] = {"kind": "ssh", "prov": v["prov"], "host": v["host"].strip(), "user": v["user"].strip(),
                                "port": v["port"].strip(),
                                "path": ("/" if v["path"].strip().startswith("/") else "") +
                                        (v["path"].strip().strip("/") or "backups"),
                                "label": f"{v['user'].strip()}@{v['host'].strip()}"}
            self.set_status(f"🔑 Checking that {self._fb['dest']['label']} lets you in with a key…")
            self._fb_ssh_check()
        self._fb_form(4, "Which computer?", fields, ok, "ssh", back=self._fb_where, validate=validate)

    @work(thread=True, exclusive=True, group="fb-ssh")
    def _fb_ssh_check(self) -> None:
        d = self._fb["dest"]
        base = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-p", d["port"], f"{d['user']}@{d['host']}"]
        # (logged in over SFTP: what the backups use — storage hosts allow nothing else, not even `true`)
        rc, out = _run_quiet(["sftp", "-b", "-", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=10", "-P", d["port"],
                              f"{d['user']}@{d['host']}"], timeout=30, input="pwd\n")
        if rc != 0:
            self.call_from_thread(self._fb_ssh_no_key, out.strip().splitlines()[-1:] or [""])
            return
        rc_b, _o = _run_quiet(base + ["borg --version"], timeout=25)   # (the scripts run plain `borg` there)
        d["has_borg"] = rc_b == 0
        # the key ssh itself uses for that computer (its settings, ~/.ssh/config) — rclone's SFTP remote gets it
        _rc, g = _run_quiet(["ssh", "-G", "-p", d["port"], f"{d['user']}@{d['host']}"], timeout=10)
        d["key"] = next((os.path.expanduser(ln.split(None, 1)[1]) for ln in g.splitlines()
                         if ln.startswith("identityfile ") and os.path.isfile(os.path.expanduser(ln.split(None, 1)[1]))),
                        "")
        self.call_from_thread(lambda: (self.set_status(f"✅ {d['label']} lets you in with a key."), self._fb_engine()))

    def _fb_ssh_no_key(self, err: list[str]) -> None:
        d = self._fb["dest"]

        def setup() -> None:
            def handle(cfg: dict | None) -> None:
                if cfg:
                    self._run_ssh_key_wizard(cfg)
                    # (the key it just authorised — the same rule the wizard itself uses)
                    pub = cfg.get("selected_pub", "")
                    d["wizard_key"] = str(SSH_DIR / (cfg.get("key_name", "").strip() or "id_ed25519")) \
                        if cfg.get("gen_new") or not pub else str(Path(pub).with_suffix(""))
                    self._fb_ssh_check()
                else:
                    self._fb_ssh()
            self.push_screen(SshKeyWizardModal(list_local_ssh_pubkeys(), target=d["label"], port=d["port"]), handle)
        self._menu_fns(f"🔑 {d['label']} didn't let you in with a key ({(err[0] or 'no answer')[:120]})", [
            ("🔑 Set up key login now (it asks for your password there, once)", setup),
            *([("ℹ️ How to add the key at " + BACKUP_PROVIDERS[d["prov"]]["title"], lambda: (self._show_text(
                f"🔑 {BACKUP_PROVIDERS[d['prov']]['title']}", BACKUP_PROVIDERS[d["prov"]]["key"].format(
                    key="~/.ssh/id_ed25519", user=d["user"], host=d["host"]) + "\n\n" +
                BACKUP_PROVIDERS[d["prov"]]["note"]), self._fb_ssh_no_key(err)))]
              if d.get("prov") in BACKUP_PROVIDERS else []),
            ("🔄 Try again (I fixed it myself)", self._fb_ssh_check),
            ("‹ Back — change the address or user", self._fb_ssh),
            ("❓ Why a key?", lambda: (self._show_text("❓ Another computer over SSH", FB_LEARN["ssh"]),
                                      self._fb_ssh_no_key(err)))])

    # 3. the place: Backblaze B2 / S3 — an rclone remote made for it (its keys into rclone's settings, never argv)
    def _fb_unique_remote(self, base: str) -> str:
        made = self._fb.setdefault("made", {})
        if base in made:          # (made earlier in this run of the guide: used again, its settings replaced)
            return made[base]
        names = {r["name"].rstrip(":") for r in get_rclone_remotes_detailed()}
        name, n = base, 2
        while name in names:
            name, n = f"{base}-{n}", n + 1
        made[base] = name
        return name

    def _fb_b2(self) -> None:
        fields = [
            {"kind": "input", "id": "account", "label": "keyID (from Backblaze › App Keys):", "value": ""},
            {"kind": "input", "id": "key", "label": "applicationKey:", "value": "", "password": True},
            {"kind": "input", "id": "bucket", "label": "Bucket name:", "value": ""},
            {"kind": "input", "id": "path", "label": "Folder in the bucket:", "value": "backups"},
        ]

        def validate(v: dict) -> str | None:
            if not v["account"].strip() or not v["key"].strip():
                return "Paste the keyID and the applicationKey (❓ Explain says where they are)."
            if not re.fullmatch(r"[a-z0-9-]{6,50}", v["bucket"].strip()):
                return "Type the bucket's name (6–50 lowercase letters, digits and -)."
            return None

        def ok(v: dict) -> None:
            name = self._fb_unique_remote("b2-backup")
            self._fb_make_remote(name, "b2", {"account": (v["account"].strip(), False),
                                              "key": (v["key"].strip(), False)},
                                 f"{v['bucket'].strip()}/{v['path'].strip().strip('/') or 'backups'}", "Backblaze B2")
        self._fb_form(4, "Your Backblaze B2 bucket", fields, ok, "b2", back=self._fb_where, validate=validate)

    def _fb_s3(self) -> None:
        provs = [("Amazon S3", "AWS"), ("Wasabi", "Wasabi"), ("Cloudflare R2", "Cloudflare"),
                 ("Another S3-compatible service (MinIO, a NAS…)", "Other")]
        fields = [
            {"kind": "select", "id": "prov", "label": "Which service?", "options": provs, "value": "AWS"},
            {"kind": "input", "id": "endpoint", "label": "Endpoint (not for Amazon S3):", "value": "",
             "placeholder": "s3.eu-central-1.wasabisys.com   or   https://<account>.r2.cloudflarestorage.com"},
            {"kind": "input", "id": "region", "label": "Region (Amazon S3 only):", "value": "us-east-1"},
            {"kind": "input", "id": "akey", "label": "Access key ID:", "value": ""},
            {"kind": "input", "id": "skey", "label": "Secret access key:", "value": "", "password": True},
            {"kind": "input", "id": "bucket", "label": "Bucket name:", "value": ""},
            {"kind": "input", "id": "path", "label": "Folder in the bucket:", "value": "backups"},
        ]

        def validate(v: dict) -> str | None:
            if not v["akey"].strip() or not v["skey"].strip():
                return "Paste the access key ID and the secret access key."
            if v["prov"] != "AWS" and not v["endpoint"].strip():
                return "Type the service's endpoint (it's in the service's documentation or console)."
            if not re.fullmatch(r"[a-z0-9.-]{3,63}", v["bucket"].strip()):
                return "Type the bucket's name (lowercase letters, digits, . and -)."
            return None

        def ok(v: dict) -> None:
            vals = {"provider": (v["prov"], False), "access_key_id": (v["akey"].strip(), False),
                    "secret_access_key": (v["skey"].strip(), False)}
            if v["prov"] == "AWS":
                vals["region"] = (v["region"].strip() or "us-east-1", False)
            else:
                vals["endpoint"] = (v["endpoint"].strip(), False)
            self._fb_make_remote(self._fb_unique_remote("s3-backup"), "s3", vals,
                                 f"{v['bucket'].strip()}/{v['path'].strip().strip('/') or 'backups'}", provs[[p[1] for p in provs].index(v["prov"])][0])
        self._fb_form(4, "Your S3 bucket", fields, ok, "s3", back=self._fb_where, validate=validate)

    def _fb_need_rclone(self, retry) -> bool:
        """rclone is needed for cloud storage: offered for install right here, then on with your answers kept."""
        if shutil.which("rclone"):
            return True

        def install() -> None:
            self._menu_fns("📦 Installing rclone — when it's done:", [
                ("▶ Go on — it's installed now", retry), ("‹ Back — choose another place", self._fb_where)])
            self.check_utility_dependencies(force_prompt=True, dep_ids_override=["rclone"],
                                            label_override="the first-backup guide (cloud storage)")
        self._menu_fns("📦 Cloud storage needs rclone — install it, then go on (your answers are kept)", [
            ("📦 Install it now", install), ("▶ Go on — it's installed now", retry),
            ("‹ Back — choose another place", self._fb_where)])
        return False

    def _fb_make_remote(self, name: str, rtype: str, values: dict, path: str, label: str) -> None:
        if not self._fb_need_rclone(lambda: self._fb_make_remote(name, rtype, values, path, label)):
            return
        fh_keep(rclone_config_path(), f"before adding the rclone remote {name}: (first-backup guide)")
        ok, err = rclone_conf_put(name, values, rtype=rtype)
        if not ok:
            self._result("☁️ Cloud storage", False, err)
            return
        self._fb["dest"] = {"kind": rtype, "remote": name, "path": path, "label": f"{label} ({name}:{path})"}
        self.set_status(f"☁️ Checking that {label} answers…")
        self._fb_remote_check(name, path.split("/", 1)[0])

    @work(thread=True, exclusive=True, group="fb-remote")
    def _fb_remote_check(self, name: str, top: str) -> None:
        rc, out = _run_quiet(["rclone", "lsf", "--max-depth", "1", f"{name}:{top}"], timeout=60)
        if rc == 0:
            self.call_from_thread(lambda: (self.set_status(f"✅ {name}: answers."), self._fb_engine()))
            return
        last = (out.strip().splitlines() or ["no answer"])[-1][:300]

        def failed() -> None:
            self._menu_fns(f"☁️ It didn't answer: {last}", [
                ("‹ Back — check the keys and the bucket name", self._fb_where),
                ("🔄 Try again", lambda: self._fb_remote_check(name, top)),
                (f"Go on anyway (the remote '{name}' is kept — ☁️ Remotes can change it)", self._fb_engine)])
        self.call_from_thread(failed)

    # 3. the place: Google Drive / OneDrive / Dropbox — rclone signs in through the browser
    def _fb_consumer(self) -> None:
        prev = self._fb.get("consumer_prev") or {}
        fields = [{"kind": "select", "id": "svc", "label": "Which account?", "value": prev.get("svc", "drive"),
                   "options": [("Google Drive", "drive"), ("Microsoft OneDrive", "onedrive"), ("Dropbox", "dropbox")]},
                  {"kind": "input", "id": "path", "label": "Folder in it:", "value": prev.get("path", "backups")},
                  {"kind": "note", "value": "Google Drive only, optional — your own Google client ID (when Google says "
                                            "\"rate limit\": the button below says how to make one):"},
                  {"kind": "input", "id": "cid", "label": "   Client ID:", "value": prev.get("cid", ""),
                   "placeholder": "123456789-abc….apps.googleusercontent.com"},
                  {"kind": "input", "id": "csecret", "label": "   Client secret:", "value": "", "password": True},
                  {"kind": "button", "id": "fb-gid", "label": "🔑 How to make my own Google client ID",
                   "on_press": lambda m: self._show_text("🔑 Your own Google client ID", FB_LEARN["gdrive_id"])},
                  {"kind": "note", "value": "Next, rclone signs in: a page opens in your web browser — allow the "
                                            "access there, then come back here."}]

        def validate(v: dict) -> str | None:
            if v["svc"] == "drive" and bool(v["cid"].strip()) != bool(v["csecret"].strip()):
                return "Give both the client ID and the client secret (or neither)."
            if v["cid"].strip() and not re.fullmatch(r"[A-Za-z0-9._-]+\.apps\.googleusercontent\.com", v["cid"].strip()):
                return "A Google client ID ends in .apps.googleusercontent.com."
            return None

        def ok(v: dict) -> None:
            label = {"drive": "Google Drive", "onedrive": "OneDrive", "dropbox": "Dropbox"}[v["svc"]]
            if not self._fb_need_rclone(lambda: ok(v)):
                return
            base = v["svc"] if v["svc"] != "drive" else "gdrive"
            if base in self._fb.get("made", {}) and self._fb.get("signed_in", {}).get(base):
                path = v["path"].strip().strip("/") or "backups"          # (signed in already, in this run)
                name = self._fb["made"][base]
                self._fb["dest"] = {"kind": "consumer", "remote": name, "path": path, "label": f"{label} ({name}:{path})"}
                self._fb_engine()
                return
            self._fb["consumer_prev"] = {k: v[k] for k in ("svc", "path", "cid")}
            name = self._fb_unique_remote(base)
            has_browser = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and \
                not os.environ.get("SSH_CONNECTION")
            local = [] if has_browser else ["config_is_local=false"]
            fh_keep(rclone_config_path(), f"before adding the rclone remote {name}: (first-backup guide)")
            if v["svc"] == "drive" and v["cid"].strip():
                # your own client ID: written into rclone.conf first (the secret never on a command line), then
                # rclone signs in with it (`config update` keeps what's in the file and still runs the sign-in)
                ok_p, err = rclone_conf_put(name, {"client_id": (v["cid"].strip(), False),
                                                   "client_secret": (v["csecret"].strip(), False),
                                                   "scope": ("drive", False)}, rtype="drive")
                if not ok_p:
                    self._result(f"☁️ {label}", False, err)
                    return
                cmd = ["rclone", "config", "update", name, "scope=drive"] + local
            else:
                cmd = ["rclone", "config", "create", name, v["svc"]] + local
            with self.suspend():
                print(f"\n>>> {shlex.join(cmd)}\n\nSign in to {label} in the page that opens, and allow rclone. "
                      "(No browser here? rclone shows what to run on a computer with one.)\n", flush=True)
                rc = subprocess.run(cmd).returncode
                if not has_browser and not rclone_signed_in(name):
                    # (without a browser `config create` ends with "fine" and no sign-in at all: every backup then failed.
                    # `reconnect` is the one that asks)
                    if name not in [r.rstrip(":") for r in _quiet_out(["rclone", "listremotes"]).split()]:
                        rclone_conf_put(name, {}, rtype=v["svc"])     # (OneDrive: nothing was kept)
                    print("\nNo browser on this screen. Answer 'n' to \"Use web browser to automatically authenticate\": rclone then "
                          "shows a line to run on a computer that has one, and asks for what it prints.\n", flush=True)
                    rc = subprocess.run(["rclone", "config", "reconnect", f"{name}:"]).returncode
                if rc == 0 and not rclone_signed_in(name):
                    print("\n!!! No sign-in was saved.")
                    rc = 1
                try:
                    input("\nPress Enter to go back to backupmanager… ")
                except EOFError:
                    pass
            if rc != 0:
                self._menu_fns(f"☁️ Signing in to {label} didn't finish (rclone exit {rc})", [
                    *([("🔑 Google said \"rate limit\" (Error 403)? Use my own Google client ID — how, then try again",
                        lambda: (self._show_text("🔑 Your own Google client ID", FB_LEARN["gdrive_id"]),
                                 self._fb_consumer()))] if v["svc"] == "drive" else []),
                    ("🔄 Try again", self._fb_consumer), ("‹ Back", self._fb_where)])
                return
            self._fb.setdefault("signed_in", {})[base] = True
            path = v["path"].strip().strip("/") or "backups"
            self._fb["dest"] = {"kind": "consumer", "remote": name, "path": path, "label": f"{label} ({name}:{path})"}
            self._fb_engine()
        self._fb_form(4, "Which account?", fields, ok, "consumer", back=self._fb_where, validate=validate)

    # 3. the place: an rclone remote already set up
    def _fb_remote(self) -> None:
        remotes = get_rclone_remotes_detailed()
        if not remotes:
            self._menu_fns("☁️ No remotes set up yet", [("‹ Back — choose another kind of place", self._fb_where)])
            return
        opts = [(f"{r['name'].rstrip(':')} ({r['type']})", r["name"].rstrip(":")) for r in remotes]
        sub = f"{self._fb['host']}-…"

        def browse(modal, inp) -> None:
            remote = modal.collect().get("remote", "") + ":"

            def chosen(path) -> None:
                if path is not None:
                    inp.value = path
            self.push_screen(FolderBrowserModal(remote, remote.rstrip(":"), inp.value.strip(),
                                                title=f"☁️ Choose a folder on {remote.rstrip(':')} — a '{sub}' folder "
                                                      "is made inside it", show_files=True), chosen)
        prev = self._fb.get("dest") if (self._fb.get("dest") or {}).get("kind") == "remote" else {}
        fields = [{"kind": "select", "id": "remote", "label": "Which remote?", "options": opts,
                   "value": prev.get("remote") if prev.get("remote") in [o[1] for o in opts] else opts[0][1]},
                  {"kind": "input", "browse": browse, "id": "path", "label": "Folder on it (📂 Browse):",
                   "value": prev.get("path", "backups")}]

        def ok(v: dict) -> None:
            path = remote_path(v["path"]) or "backups"
            self._fb["dest"] = {"kind": "remote", "remote": v["remote"], "path": path,
                                "label": f"{v['remote']}:{path}"}
            self._fb_engine()
        self._fb_form(4, "Which remote?", fields, ok, "remote", back=self._fb_where)

    def _fb_back_to_place(self) -> None:
        {"drive": self._fb_drive, "folder": self._fb_folder, "ssh": self._fb_ssh, "b2": self._fb_b2, "s3": self._fb_s3,
         "consumer": self._fb_consumer, "remote": self._fb_remote}[self._fb["dest_kind"]]()

    # after the place: what the chosen tool needs there
    def _fb_engine(self) -> None:
        d, eng = self._fb["dest"], self._fb.get("engine") or "restic"
        if eng == "borg" and d["kind"] == "ssh" and not d.get("has_borg", True):
            self._menu_fns(f"📦 Borg isn't installed on {d.get('label') or 'that computer'} — a Borg backup over SSH "
                           "needs borg on both sides (restic and Kopia need nothing there).", [
                ("‹ Choose another place", self._fb_where), ("‹ Choose another tool", self._fb_tool)])
            return
        if (self._fb.get("preset") or {}).get("excludes") and eng not in ("restic", "borg"):
            # (what this backup must leave out is given as full paths — a database's live files, other VMs' disks:
            # Kopia's and tar's rules don't take those. Asked, never switched behind your back)
            def use_restic() -> None:
                self._fb["engine"] = "restic"
                self._fb_engine()
            self._menu_fns(f"📦 This backup has to leave some folders out ({len(self._fb['preset']['excludes'])}, "
                           f"e.g. a database's live files) — {eng.capitalize()} can't be told to by their full path.", [
                ("🛡 Use restic for this backup", use_restic), ("‹ Choose another tool", self._fb_tool)])
            return
        gone = self._fb_engine_missing(eng)
        if not gone:
            self._fb_when()
            return

        def again() -> None:
            if self._fb_engine_missing(eng):
                self.notify(f"Still not installed: {', '.join(self._fb_engine_missing(eng))}.", timeout=6)
                self._fb_engine()
            else:
                self._fb_when()

        def install() -> None:
            # (this menu first, the installer on top of it: when the installer closes, you're back here)
            self._menu_fns(f"📦 Installing {', '.join(gone)} — when it's done:", [
                ("▶ Go on — it's installed now", again), ("‹ Back — choose another place", self._fb_where)])
            self.check_utility_dependencies(force_prompt=True, dep_ids_override=gone,
                                            label_override=f"the first-backup guide ({eng})")
        self._menu_fns(f"📦 Needed for {eng} there: {', '.join(gone)} — install it, then go on (your answers "
                       "are kept)", [
            ("📦 Install it now", install),
            ("▶ Go on — it's installed now", again),
            ("‹ Back — choose another place", self._fb_where)])

    def _fb_engine_missing(self, engine: str) -> list[str]:
        """Programs a tool's job needs that aren't installed (plain archives: tar, zstd, and gpg when encrypted)."""
        need = {"restic": ["restic"], "borg": ["borg"], "kopia": ["kopia"],
                "tar": ["tar", "zstd"] + ([] if self._fb["dest"]["kind"] in ("drive", "folder") else ["gpg"])}[engine]
        if self._fb["dest"]["kind"] not in ("drive", "folder", "ssh") or (engine in ("kopia", "tar") and
                                                                          self._fb["dest"]["kind"] == "ssh"):
            need = need + ["rclone"]
        return [n for n in need if not shutil.which(n)]

    # 5. how often, how long
    def _fb_when(self) -> None:
        prev = self._fb.get("when") or {}
        fields = [
            {"kind": "select", "id": "sched", "label": "How often?", "value": prev.get("sched", "*-*-* 02:00:00"),
             "options": [("Every night at 2:00", "*-*-* 02:00:00"), ("Every 6 hours", "*-*-* 00/6:00:00"),
                         ("Every hour", "hourly"), ("Once a week (Sunday 3:00)", "Sun *-*-* 03:00:00")]},
            {"kind": "select", "id": "keep", "label": "How far back can you go?", "value": prev.get("keep", "standard"),
             "options": [(label, k) for k, (label, *_n) in FB_KEEP.items()]},
        ]

        def ok(v: dict) -> None:
            self._fb["when"] = v
            self._fb_password()
        self._fb_form(5, "How often?", fields, ok, "when", back=self._fb_back_to_place)

    # 6. the password
    def _fb_password(self) -> None:
        if self._fb["engine"] == "tar" and self._fb["dest"]["kind"] in ("drive", "folder"):
            # (plain archives on your own drive: not encrypted — anywhere else they are, with a password)
            self._fb["pw"] = {"how": "none"}
            self._fb_summary()
            return
        prev = self._fb.get("pw") or {}
        fields = [
            {"kind": "select", "id": "how", "label": "The backup's password:", "value": prev.get("how", "make"),
             "options": [("Make one for me — long and random, saved where only I can read it (recommended)", "make"),
                         ("I'll type my own", "own")]},
            {"kind": "input", "id": "pw1", "label": "Your password (if you type your own; 12 characters or more):",
             "value": "", "password": True},
            {"kind": "input", "id": "pw2", "label": "The same again:", "value": "", "password": True},
            {"kind": "note", "value": "[yellow]Without the password the backup can't be opened — not even by you. "
                                      "Keep a copy away from this computer (the 🧾 Disaster-Recovery Sheet).[/yellow]"},
        ]

        def validate(v: dict) -> str | None:
            if v["how"] == "own":
                if len(v["pw1"]) < 12:
                    return "Use 12 characters or more (a few words in a row is easy to remember)."
                if v["pw1"] != v["pw2"]:
                    return "The two passwords aren't the same."
                if "\n" in v["pw1"]:
                    return "The password can't have a line break."
                return typed_password_problem(v["pw1"])
            return None

        def ok(v: dict) -> None:
            self._fb["pw"] = {"how": v["how"], "pw": v["pw1"] if v["how"] == "own" else ""}
            self._fb_summary()
        self._fb_form(6, "The backup's password", fields, ok, "password", back=self._fb_when, validate=validate)

    # 7. the summary — nothing is made before this
    def _fb_summary(self) -> None:
        fb, d = self._fb, self._fb["dest"]
        label, kd, kw, km = FB_KEEP[fb["when"]["keep"]]
        sched = dict([("*-*-* 02:00:00", "every night at 2:00"), ("*-*-* 00/6:00:00", "every 6 hours"),
                      ("hourly", "every hour"), ("Sun *-*-* 03:00:00", "every Sunday at 3:00")])[fb["when"]["sched"]]
        repo = fb_repo(fb["engine"], d, fb["host"], self._fb_job_name(fb["engine"]))
        lines = [f"What:      {', '.join(fb['sources'])}" + (" (caches and the trash skipped)" if fb.get("home_all") else ""),
                 f"Where:     {d['label']}", f"           → {repo}",
                 f"Tool:      {FB_ENGINE_LABEL[fb['engine']].split(' — ')[0]}",
                 f"When:      {sched}",
                 f"Keeps:     " + (f"the last {kd} archives (each one is a full copy)" if fb["engine"] == "tar" else
                                   label.split(" — ")[1] if " — " in label else label),
                 "Password:  " + ({"make": "made for you, saved in ~/.config/backupmanager (only you can read it)",
                                   "own": "the one you typed (also saved, so scheduled backups can use it)",
                                   "none": "none — plain archives on your own drive aren't encrypted"}[fb["pw"]["how"]])]
        if d["kind"] == "folder":
            lines.append("\n⚠️ This copy is on the same computer: add a second destination elsewhere later.")
        fields = [{"kind": "text", "value": "\n".join(lines)},
                  {"kind": "note", "value": "Everything it makes is a plain script and a timer you can read and run "
                                            "without this program."}]
        back = self._fb_when if fb["pw"]["how"] == "none" else self._fb_password   # (no password step: tar here)
        self._fb_form(7, "Ready — here's your backup", fields, lambda v: self._fb_create(), "where",
                      back=back, confirm="Create it", variant="success")

    def _fb_create(self) -> None:
        fb, d = self._fb, self._fb["dest"]
        engine = fb["engine"]
        if self._fb_engine_missing(engine):
            self._fb_engine()
            return
        # (first: if this can't be done, nothing else is made — no remote, no folders left behind)
        if not self._fb_root_markers(fb["sources"]):
            return
        if d["kind"] in ("drive", "folder"):
            try:
                Path(d["path"]).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                self._result("🚀 First backup", False, f"Couldn't make {d['path']}: {e.strerror or e}")
                return
        if d["kind"] == "ssh" and engine in ("kopia", "tar") and not d.get("remote"):
            # (kopia and plain archives reach the other computer through an rclone SFTP remote, made now)
            key = next((k for k in (d.get("wizard_key"), d.get("key")) if k and os.path.isfile(k)), "") or \
                next((str(SSH_DIR / k) for k in ("id_ed25519", "id_ecdsa", "id_rsa") if (SSH_DIR / k).exists()), "")
            name = self._fb_unique_remote(f"sftp-{re.sub(r'[^A-Za-z0-9-]', '-', d['host'])[:30]}")
            ok, msg = rclone_create_sftp_remote(name, d["host"], d["user"], d["port"], key)
            if not ok:
                self._result("🚀 First backup", False, f"Couldn't make the SFTP remote for {d['label']}: {msg}")
                return
            d["remote"] = name
        # (a name whose password file is still kept — from a job removed earlier — is never reused: a typed password
        # would replace the only key to that job's backups)
        name = self._fb_job_name(engine)
        repo = fb_repo(engine, d, fb["host"], name)
        if d["kind"] == "ssh" and engine == "borg":   # (borg makes only the last folder: the ones above it, now)
            parent = repo.split("/./", 1)[-1].rsplit("/", 1)[0] if "/./" in repo else \
                "/" + repo.split("/", 3)[-1].rsplit("/", 1)[0]
            _run_quiet(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-p", d["port"],
                        f"{d['user']}@{d['host']}", f"mkdir -p {shlex.quote(parent)}"], timeout=30)
        excl = "*.tmp,*.part,*~"
        for x in (fb.get("preset") or {}).get("excludes") or []:     # (a plugin's: e.g. a live database folder)
            if os.path.isabs(str(x)) and os.path.lexists(str(x)):      # (a real folder, not a pattern)
                x = path_as_exclude(engine, str(x), next((s for s in fb["sources"] if str(x).startswith(s.rstrip("/") + "/")), ""))
            excl += "," + str(x).replace(",", "?")
        if fb.get("home_all"):
            excl += ",.cache,.local/share/Trash,node_modules,.var/app/*/cache,Downloads/*.iso"
        # (a folder that's a link, like Documents on a second disk: the folder it points to, for every tool)
        fb["sources"], excl, _notes = resolve_link_sources(list(fb["sources"]), excl, engine)
        _label, kd, kw, km = FB_KEEP[fb["when"]["keep"]]   # (plain archives: the last kd of them)
        own = fb["pw"].get("pw", "") if fb["pw"]["how"] == "own" else ""
        if engine == "restic":
            self._commit_restic_entry({"name": name, "source": fb["sources"][0], "sources": fb["sources"], "repo": repo,
                                       "schedule": fb["when"]["sched"], "keep_daily": kd, "keep_weekly": kw,
                                       "keep_monthly": km, "excludes": excl, "custom_pass_file": "", "raw_pass": own,
                                       "create_marker": True, "import_existing": False})
            job = next((j for j in self.state.get("restic_jobs", []) if j["name"] == name), None)
        else:
            self._commit_backup_entry(engine, {"name": name, "source": fb["sources"], "repo": repo,
                                               "sched-custom": fb["when"]["sched"], "keep_daily": kd, "keep_weekly": kw,
                                               "keep_monthly": km, "keep_yearly": 0, "keep_last": kd,
                                               "excludes": excl.replace(",", "\n"), "rawpass": own, "marker": True,
                                               "compression": "zstd",
                                               "encrypt": fb["pw"]["how"] != "none"}, None)
            job = next((j for j in self.state.get("backup_jobs", []) if j["name"] == name and
                        j.get("engine") == engine), None)
        if not job:
            self._result("🚀 First backup", False, "The job couldn't be created — see the status line.")
            return
        if (fb.get("preset") or {}).get("pre_steps"):   # (a plugin's steps before each backup: e.g. a database dump)
            job["pre_steps"] = list(fb["preset"]["pre_steps"])
            if fb["preset"].get("pre_strict"):      # (a failed step stops the backup: e.g. no dump, no backup)
                job["pre_strict"] = True
            ok_h, msg_h = write_job_side_files(engine, job)
            save_state(self.state)
            if not ok_h:
                self.notify(f"⚠️ The steps before each backup weren't written: {msg_h}", severity="warning", timeout=12)
        log_activity("Setup", f"First-backup guide made {name} ({engine}): {', '.join(fb['sources'])} → {repo}")
        self._firstrun_after_create(job, name, engine)

    def _fb_job_name(self, engine: str) -> str:
        """my-files, or my-files-2… — never a name a job has, nor one whose password file is still kept (from a job
        removed earlier: a typed password would replace the only key to its backups)."""
        names = taken_job_names(self.state)
        pw_of = lambda nm: RESTIC_SECRETS_DIR / (f"{nm}.pass" if engine == "restic" else f"{engine}-{nm}.pass")  # noqa: E731
        base = re.sub(r"[^a-z0-9-]", "-", str((self._fb.get("preset") or {}).get("name") or "my-files").lower())[:30] \
            or "my-files"
        name, n = base, 2
        while name in names or pw_of(name).exists():
            name, n = f"{base}-{n}", n + 1
        return name

    def _ask_who_hears(self, title: str, then=None) -> None:
        """No alerts are set up: ask once who should hear about trouble. THEN runs after any answer."""
        go_on = then or (lambda: None)
        tool = bool(shutil.which("notify-send"))
        screen = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))

        def desktop_on() -> None:
            self.state.setdefault("notify", {})["desktop"] = True
            save_state(self.state)
            self.notify("🖥 Desktop notifications are on (more choices: 🔔 Alerts)." if tool else
                        "🖥 Desktop notifications are on, but nothing shows until notify-send is installed: libnotify-bin "
                        "(Debian/Ubuntu) or libnotify.", severity="information" if tool else "warning", timeout=8 if tool else 20)
            go_on()

        def others() -> None:
            self._switch_to_view("view-notify")
            go_on()
        # (recommended only where it can show: never on a server without a desktop)
        desk = ("🖥 A notification on this computer's desktop" + (
            " (needs notify-send, which isn't installed)" if not tool else
            " (recommended — nothing to set up)" if screen else " (shows only while you're logged in to a desktop here)"), desktop_on)
        phone = ("📱 My phone or email (ntfy, email, Discord…) — opens 🔔 Alerts" + ("" if tool and screen else " (recommended)"), others)
        self._menu_fns(title, [*([desk, phone] if tool and screen else [phone, desk]), ("Nobody for now", go_on)])

    def _firstrun_after_create(self, job: dict, name: str, engine: str, pw_saved: bool = False) -> None:
        """After the guide made the job: its password (made here: shown once, and saved somewhere off this computer
        before going on — kept only here, a dead computer would take every backup with it), who hears about
        failures, and the first run."""
        # (the guide made a job of this tool: its page is turned on quietly — never a "this plugin is off" question
        # in the middle of a first backup)
        view = "view-restic" if engine == "restic" else BACKUP_ENGINES.get(engine, {}).get("view", "")
        pid = PLUGIN_OF_VIEW.get(view, "")
        if view in HIDDEN_VIEWS and pid and not PLUGINS.get(pid, {}).get("module"):
            self._plugin_on(pid, quiet=True)
        if engine == "restic":
            self._switch_to_view("view-restic")
        how = (getattr(self, "_fb", None) or {}).get("pw", {}).get("how")
        if not pw_saved and how == "make" and job.get("password_file"):
            self._firstrun_password(job, name, engine)
            return
        if not pw_saved and how == "own":
            self.notify("🔑 Keep the password you typed somewhere other than this computer (a password manager) — "
                        "the backup can't be opened without it.", severity="warning", timeout=15)
        if not os_alerts_go_to(self.state, {}):      # (a backup that fails without anyone knowing is the commonest way to lose data)
            self._ask_who_hears(f"✅ '{name}' is set up. 🔔 Who should hear about it when a backup fails?",
                                lambda: self._firstrun_next(job, name, engine))
            return
        self._firstrun_next(job, name, engine)

    def _firstrun_next(self, job: dict, name: str, engine: str = "restic") -> None:
        run = (lambda: self.run_restic_action_worker(job, mode="backup")) if engine == "restic" else \
            (lambda: self.run_engine_script_worker(engine, job, "run"))
        first = [("▶ Run the first backup now and prove it works — then a few files are restored from it and "
                  "compared with yours (recommended)", lambda: self._firstrun_run_and_prove(job, name, engine))]
        self._menu_fns(f"✅ '{name}' is set up", first + [
            ("▶ Run the first backup now (then it runs on its schedule)" if not first else
             "▶ Just run the first backup now (no restore test)", run),
            ("🛟 Show my Recovery Scorecard (what else to protect)", lambda: self._switch_to_view("view-recovery")),
            ("🧾 Print the Disaster-Recovery Sheet (how to get it all back — never the password)",
             self._firstrun_dr_sheet),
            ("Later", lambda: None)])

    @work(group="restic-action")
    async def _firstrun_run_and_prove(self, job: dict, name: str, engine: str = "restic") -> None:
        """The first backup, then the proof (the owner, 2026-12-14): a few of its files restored into a temporary
        folder and compared with yours — "Am I protected?" answered on day one. Written to the drill log the
        Scorecard reads, so the restore counts as proven."""
        restic = engine == "restic"
        if restic and not shutil.which("restic"):
            self.check_utility_dependencies("view-restic", silent_if_ok=False)
            return
        script = SCRIPTS_DIR / f"restic-backup-{name}.sh" if restic else backup_script_path(engine, name)
        if not script.exists():
            (generate_restic_backup_files if restic else generate_engine_backup_files)(job, self.state)
        logs = RESTIC_LOGS_DIR if restic else backup_logs_dir(engine)
        self.set_status(f"⏳ First backup of '{name}'…")
        rc, out = await self._run_backup_with_progress(
            f"💾 First backup — {name}", [str(script)], {**os.environ, "REPO_INDEX": "1", "BM_MANUAL": "1"},
            logs, name, restic=restic, job_key=f"{engine}:{name}")
        self.refresh_all()
        if self._left_alone(out, name):
            return
        # (restic 3: some files couldn't be read — the backup is there, the ⚠️ report says which; borg 1: warnings)
        # (the generated Borg script already turns borg's own warnings into 0: its 1 is a failure)
        if rc not in ((0, 3) if restic else (0,)):
            self._result("🚀 First backup", False, f"The first backup of '{name}' didn't finish (exit {rc}) — the "
                         "progress window and 📜 Logs say why. Nothing was restored. Fix it, then ▶ run it again from "
                         "the job's menu (its ⋯ › 🧪 Restore Drill proves it afterwards).")
            return
        self.set_status(f"🧪 Proving '{name}': restoring a few files from it and comparing them with yours…")
        lines: list[str] = []
        try:
            code = await asyncio.to_thread(run_restore_drill, engine, name, 3, 50, lines.append)
        except Exception as e:  # noqa: BLE001
            code, lines = 1, lines + [f"❌ {e}"]
        try:     # (the drill log the Scorecard and the job's page read: "restore proven")
            Path(logs).mkdir(parents=True, exist_ok=True)
            (Path(logs) / f"drill-{job_stem(engine, job)}-{time.strftime('%Y-%m-%d_%H-%M-%S')}.log").write_text(
                "\n".join(lines) + "\n")
        except OSError:
            pass
        self.set_status("")
        got = [ln.strip() for ln in lines if ln.strip().startswith(("✅", "↻"))]
        partial = restic and rc == 3
        left = skipped_folders(engine, job)     # (a run that skips a folder ends well: "your backup works" was said without it)
        if code == 0 and left:
            self._menu_fns(
                f"⚠️ The backup ran, but {len(left)} of your folders {'is' if len(left) == 1 else 'are'} NOT in it:\n"
                + "\n".join(f"  • {x}" for x in left[:8]) + "\n\nThey were empty or couldn't be reached (a drive that isn't "
                f"connected?). {len(got)} files from the other folders were restored and matched yours. Connect the drive and run the "
                "job again: it takes them in by itself.",
                [("📄 Show the log", lambda: self._switch_to_view("view-logs")),
                 ("🛟 Show my Recovery Scorecard", lambda: self._switch_to_view("view-recovery")),
                 ("✅ Done", lambda: None)])
        elif code == 0 and partial:
            self._menu_fns(
                f"⚠️ Your backup works — but it couldn't read everything.\n\n{len(got)} of its files were restored "
                "and matched yours, but some files or folders couldn't be read, so they aren't in it. 📜 Logs › 📄 "
                "Skipped Files lists them and why; the job's 🔍 What can it read? says how to fix it.",
                [("📄 Show what was skipped", lambda: self._switch_to_view("view-logs")),
                 ("🛟 Show my Recovery Scorecard", lambda: self._switch_to_view("view-recovery")),
                 ("✅ Done", lambda: None)])
        elif code == 0:
            self._menu_fns(
                f"✅ Your backup works.\n\n'{name}' ran, and {len(got)} of its files were restored from it into a "
                "temporary folder and matched yours:\n" + "\n".join(got[:3]) + "\n\nThe temporary copies are gone. "
                "From now on it runs on its schedule; a monthly 🧪 restore drill keeps proving it (the job's menu).",
                [("🛟 Show my Recovery Scorecard (what else to protect)", lambda: self._switch_to_view("view-recovery")),
                 ("🧾 Print the Disaster-Recovery Sheet (how to get it all back — never the password)",
                  self._firstrun_dr_sheet),
                 ("✅ Done", lambda: None)])
        else:
            self._result("🧪 The backup ran, but the restore test didn't pass", False,
                         "\n".join(lines[-15:]) + "\n\nThe backup itself finished. Run 🧪 Restore Drill from the "
                         "job's menu to try again, and check 📜 Logs — a backup you can't restore from doesn't "
                         "protect anything yet.")

    def _firstrun_dr_sheet(self) -> None:
        self._switch_to_view("view-recovery")
        fn = getattr(self, "_recovery_sheet_make", None)
        if fn:
            fn()

    def _fb_root_markers(self, sources: list[str]) -> bool:
        """Folders you can read but not write in (Immich keeps its photos in root's folders): their .sync marker —
        without it every backup stops — is put there with sudo, in the terminal, before the job is made."""
        todo = [s for s in sources if os.path.isdir(s) and not os.access(s, os.W_OK)
                and marker_status(s)["state"] == "missing"]     # (lost / replaced: the normal refusal, never this)
        if not todo:
            return True
        for s in todo:
            why = unmounted_drive_problem(s, self.state.get("mounts", []))
            if why:
                self._result("🚀 First backup", False, f"{s}: {why} Mount it first — nothing was set up.")
                return False
            try:
                st = os.stat(s)
            except OSError as e:
                self._result("🚀 First backup", False, f"{s}: {e.strerror or e} — nothing was set up.")
                return False
            if st.st_mode & 0o022 or st.st_uid not in (0, os.getuid()):
                self._result("🚀 First backup", False, f"{s} can be changed by another account (it isn't yours or "
                             "root's, or others may write there), so its safety file can't be trusted — nothing was "
                             "set up.")
                return False
        steps, infos = [], []
        for src in todo:
            info = new_marker_info(src)
            text = MARKER_HEADER + "".join(f"{k}={info[k]}\n" for k in ("id", "created", "generation", "host",
                                                                          "location") if info.get(k))
            tmp = CONFIG_DIR / f".marker-{info['id']}"
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            tmp.write_text(text)
            steps.append(["sudo", "install", "-m", "644", str(tmp), os.path.join(src, ".sync")])
            infos.append((src, info, tmp))
        ok = self._run_terminal_steps(steps, "🧷 Some folders to back up belong to another account (root), so the "
                                             "small .sync safety file every backup checks for is put there with sudo:\n"
                                             + "\n".join(f"   {s}/.sync" for s in todo))
        for src, info, tmp in infos:
            tmp.unlink(missing_ok=True)
            if ok and os.path.isfile(os.path.join(src, ".sync")):
                fsync_folder(os.path.join(src, ".sync"), src)
                write_pin(src, info)
        if not ok:
            self._result("🚀 First backup", False, "The .sync safety files couldn't be put in:\n" +
                         "\n".join(todo) + "\n\nWithout them every backup would stop, so nothing was set up. "
                         "Try again (sudo needs your password).")
        return ok

    def _doctor_refresh_safe(self) -> None:
        fn = getattr(self, "_doctor_run", None)
        if callable(fn):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass

    def _firstrun_password(self, job: dict, name: str, engine: str, then=None) -> None:
        """The password the guide made: shown, and saved somewhere off this computer before going on (closing it is
        allowed — said, and 🩺 Setup Doctor keeps saying it). then: what follows instead of the rest of the guide."""
        nxt = then or (lambda: self._firstrun_after_create(job, name, engine, pw_saved=True))
        try:
            pw = Path(job["password_file"]).read_text().strip()
        except OSError as e:
            self._result("🔑 Your backup's password", False, f"Couldn't read {job['password_file']}: {e.strerror or e}"
                         " — copy that file somewhere safe (it's the only key to the backup).")
            nxt()
            return
        fields = [
            {"kind": "note", "value": "Your backup is locked with this password. It's kept only on this computer — "
                                      "if this computer dies or is stolen, [b]the backup can't be opened without "
                                      "it[/b]. Save it somewhere else now."},
            {"kind": "text", "value": pw},
            {"kind": "note", "value": f"[dim](It's also in {escape_markup(job['password_file'])}.)[/dim]"},
            {"kind": "select", "id": "how", "label": "How will you keep it?", "value": "",
             "options": [("— choose —", ""),
                         ("🔐 I put it in my password manager", "manager"),
                         ("📝 I wrote it down, and keep the paper somewhere safe", "paper")]},
            {"kind": "checkbox", "id": "ok", "value": False,
             "label": "It's saved somewhere that isn't this computer"},
            {"kind": "note", "value": "[dim]The 🧾 Disaster-Recovery Sheet says how to get everything back, but never "
                                      "holds passwords — keep this one with it, separately.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            if not v["how"]:
                return "Choose how you'll keep it."
            if not v["ok"]:
                return "Tick the box once it's saved — without the password, the backup can't be opened."
            return None

        def done(v: dict | None) -> None:
            if not v:           # (closed without saving it: allowed — but said, and 🩺 Setup Doctor keeps saying it)
                nxt()           # (the rest first: the warning goes on top of it, so it's seen)
                self._result("🔑 The password isn't saved anywhere else", False,
                             f"'{name}' can only be opened with its password, and it's kept only on this computer: "
                             f"{job['password_file']}\n\nIf this computer dies or is stolen, the backup is lost "
                             "with it. Save it soon — 🩺 Setup Doctor reminds you until you do.")
                return
            self.state["pw_unsaved"] = [x for x in self.state.get("pw_unsaved") or [] if x != name]
            self.state.setdefault("pw_saved", {})[name] = v["how"]
            save_state(self.state)
            log_activity("Setup", f"{name}: its password saved ({v['how']})")
            nxt()
        # (marked "not saved" until it is: quitting the app here, or a crash, still leaves the Doctor's reminder)
        self.state["pw_unsaved"] = sorted(set(self.state.get("pw_unsaved") or []) | {name})
        save_state(self.state)
        self.push_screen(FormModal(f"🔑 '{name}': save its password", fields, "✅ It's saved", "primary", validate,
                                   esc_asks=True),
                         done)
