    # =========================================================================================
    # --- TOOL UPDATES (rclone, restic, ZFS, …) ---
    # =========================================================================================
    def _compose_toolupdates_pane(self) -> ComposeResult:
        with LazyPane(id="view-toolupdates", classes="view-pane"):
            yield Label("Checks the tools backupmanager relies on against your distro's repositories and the newest "
                        "upstream releases, and warns about updates that need care. Nothing is installed without "
                        "asking.", classes="hint")
            yield Label("Not checked yet — press Check Now.", id="tu-status")
            with Horizontal(classes="toolbar"):
                yield Button("🔄 Check Now", variant="primary", id="btn-tu-check")
                yield Button("📋 Details & Warnings", id="btn-tu-details")
                yield Button("⬆ Update Selected…", variant="success", id="btn-tu-update")
                yield Button("⬆ Update All…", variant="warning", id="btn-tu-update-all")
                yield Button("🗂 Refresh Package Lists", id="btn-tu-refresh")
            yield Checkbox("Check tool versions when backupmanager starts (at most once a day)",
                           value=bool(self.state.get("tool_update_check", True)), id="tu-auto")
            yield DataTable(id="tu-table")
            yield Label("Notes for the highlighted tool:", classes="section-header")
            yield TextArea("", read_only=True, soft_wrap=True, show_line_numbers=False, id="tu-notes")

    def _tu_rows(self) -> list[dict]:
        return (getattr(self, "tool_report", None) or {}).get("rows", [])

    def _tu_selected(self) -> dict | None:
        rows = self._tu_rows()
        t = self.query_one("#tu-table", DataTable)
        if rows and t.cursor_row is not None and 0 <= t.cursor_row < len(rows):
            return rows[t.cursor_row]
        return None

    def refresh_toolupdates_page(self) -> None:
        rep = getattr(self, "tool_report", None)
        t = self.query_one("#tu-table", DataTable)
        prev = t.cursor_row
        t.clear()
        if getattr(self, "tool_checking", False):
            self.query_one("#tu-status", Label).update(f"⏳ {getattr(self, 'tool_progress', 'Checking…')}")
        elif not rep:
            self.query_one("#tu-status", Label).update("Not checked yet — press 🔄 Check Now.")
        else:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(rep["checked"]))
            n_up = sum(1 for r in rep["rows"] if r.get("update") and not r.get("blocked"))
            n_warn = sum(1 for r in rep["rows"] if r["severity"] >= 2)
            line = (f"{rep['distro']} · {DISTRO_FAMILY_LABELS.get(rep['family'], rep['family'])} · "
                    f"{rep['pm'] or 'no package manager'} · checked {when} · "
                    f"[bold]{n_up}[/bold] update(s), [bold]{n_warn}[/bold] warning(s)")
            age = rep.get("lists_age")
            if age is not None and age > 3 * 86400 and rep["pm"] in ("apt", "dnf"):
                line += (f"\n[yellow]Package lists are {int(age // 86400)} days old — press 🗂 Refresh Package Lists "
                         "for current 'Distro has' versions.[/yellow]")
            if rep["pm"] == "pacman" and not shutil.which("checkupdates"):
                line += ("\n[dim]Tip: install pacman-contrib — its `checkupdates` gives current versions without "
                         "touching your system's package databases.[/dim]")
            self.query_one("#tu-status", Label).update(line)
        for r in self._tu_rows():
            t.add_row(r["label"], r["installed"] or "?", r["source"], r["repo"] or "—", r["upstream"] or "—",
                      r["status"])
        if prev is not None and 0 <= prev < t.row_count:
            t.move_cursor(row=prev)
        self._tu_show_notes()
        busy = getattr(self, "tool_checking", False)
        self.query_one("#btn-tu-check", Button).disabled = busy
        self.query_one("#btn-tu-check", Button).label = "⏳ Checking…" if busy else "🔄 Check Now"

    def _tu_notes_text(self, r: dict) -> str:
        icon = {"block": "⛔", "warn": "⚠️", "info": "ℹ️"}
        lines = [f"{r['label']} — installed {r['installed'] or '?'} ({r['source']})"]
        if r.get("running") and r["running"] != _vs(_vt(r["installed"])):
            lines.append(f"The binary on your PATH reports {r['running']}.")
        lines.append(f"Distro has: {r['repo'] or '—'}   ·   Upstream: {r['upstream'] or '—'}   ·   {r['status']}")
        lines.append("")
        lines += [f"{icon[sev]} {text}" for sev, text in r["notes"]] or ["No known upgrade issues."]
        return "\n".join(lines)

    def _tu_show_notes(self) -> None:
        r = self._tu_selected()
        self.query_one("#tu-notes", TextArea).load_text(self._tu_notes_text(r) if r else "")

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if not self.screen_stack:      # (the app is closing: a late highlight has nothing left to show in)
            return
        if event.data_table.id == "tu-table":
            self._tu_show_notes()
        elif event.data_table.id == "remotes-table":
            self._show_remote_usage()
        elif event.data_table.id == "health-table" and "remotehealth" in NS_LOADED:
            self._health_detail()

    def _result(self, title: str, ok: bool, text: str) -> None:
        """Clear feedback for an action: a toast, the status line, and a window with the details."""
        self.notify(text.splitlines()[0][:150] if text else title, title=title,
                    severity="information" if ok else "error", timeout=8)
        self.set_status(("✅ " if ok else "❌ ") + (text.splitlines()[0] if text else title))
        self._show_text(("✅ " if ok else "❌ ") + title, text)

    def _rclone_after_change(self, before: set[str], scan: bool = True) -> None:
        """After remotes changed: refresh, and offer to look for backups on new ones."""
        self.refresh_all()
        old = {b.rstrip(":") for b in before}
        new_remotes = [r["name"] for r in self.remotes_list if r["name"].rstrip(":") not in old]
        if new_remotes and scan:
            self.set_status(f"Added remote(s): {', '.join(new_remotes)}")
            self._offer_backup_scan(new_remotes)
        elif not new_remotes:
            self.set_status("Remotes updated.")

    def _offer_backup_scan(self, new_remotes: list[str]) -> None:
        self._confirm(
            "🔎 Look for existing backups?",
            f"New remote(s): [bold]{', '.join(new_remotes)}[/bold]\n\n"
            "Scan them for existing Restic, Borg, Kopia, Clonezilla and tar backups so you can import them "
            "as jobs? (Large remotes can take a few minutes. A brand-new, empty remote has nothing to find — "
            "Cancel is fine.)",
            "Scan Now", lambda: self._start_discovery(new_remotes), variant="success",
        )

    def _rclone_classic(self) -> None:
        before = {r["name"] for r in get_rclone_remotes_detailed()}
        fh_keep(rclone_config_path(), "before the rclone config wizard")
        with self.suspend():
            subprocess.run(["rclone", "config"])
        self._rclone_after_change(before)

    def _rclone_selected_name(self) -> str:
        try:
            rt = self.query_one("#remotes-table", DataTable)
            if rt.cursor_row is not None and 0 <= rt.cursor_row < len(self.remotes_list):
                return self.remotes_list[rt.cursor_row]["name"].rstrip(":")
        except Exception:
            pass
        return ""

    def _rclone_row_action(self, a: str, name: str = "") -> None:
        name = name or self._rclone_selected_name()
        if a == "classic":
            self._rclone_classic()
        elif a == "edit":
            self._rclone_edit(name)
        elif a == "test":
            self.set_status(f"🧪 Testing {name}:…")
            self._rclone_test_worker(name)
        elif a == "reconnect":
            before = {r["name"].rstrip(":") for r in self.remotes_list}
            with self.suspend():
                print(f"\n>>> rclone config reconnect {name}:\n", flush=True)
                rrc = subprocess.run(["rclone", "config", "reconnect", f"{name}:"]).returncode
                try:
                    input("\nPress Enter to return to backupmanager… ")
                except EOFError:
                    pass
            self._rclone_after_change(before, scan=False)
            self._result(f"Reconnect {name}:", rrc == 0, f"Reconnected {name}: — the new login is saved." if rrc == 0
                         else f"rclone config reconnect {name}: failed (exit {rrc}) — see the terminal output.")
        elif a in ("rename", "copy"):
            self._rclone_rename_copy(name, a)

    def _menu_fns(self, title: str, items: list) -> None:
        """A simple pick-one window whose entries run a function."""
        fns = [f for _l, f in items]
        self.push_screen(ActionMenuModal([(l, str(i)) for i, (l, _f) in enumerate(items)], title=title),
                         lambda v: fns[int(v)]() if v is not None else None)

    def _rclone_menu(self) -> None:
        """Step 1 keeps 'new' and 'existing' apart, so adding a remote never looks like editing one."""
        sel = self._rclone_selected_name()
        names = [r["name"].rstrip(":") for r in self.remotes_list]
        items = [("➕ Add a NEW remote (guided)", self._rclone_new)]
        if names:
            items.append((f"🗂 Work with one of your {len(names)} existing remote(s) ›", self._rclone_pick_existing))
            if sel in names:
                items.append((f"✏️ Work with the selected remote: {sel} ›", lambda: self._rclone_existing_menu(sel)))
        items.append(("🖥 Open the classic 'rclone config' in the terminal", self._rclone_classic))
        self._menu_fns("⚙️ rclone remotes — what would you like to do?", items)

    def _rclone_pick_existing(self) -> None:
        items = [(f"{r['name'].rstrip(':')}  ({r.get('type', '?')})", (lambda n=r["name"].rstrip(":"):
                                                                       self._rclone_existing_menu(n)))
                 for r in self.remotes_list]
        items.append(("‹ Back", self._rclone_menu))
        self._menu_fns("🗂 Which existing remote?", items)

    def _rclone_existing_menu(self, name: str) -> None:
        typ = next((r.get("type", "") for r in self.remotes_list if r["name"].rstrip(":") == name), "")
        act = self._rclone_row_action
        self._menu_fns(f"⚙️ Existing remote: {name}" + (f" ({typ})" if typ else ""), [
            ("✏️ Edit its settings", lambda: act("edit", name)),
            ("🧪 Test it (list what's at its top level)", lambda: act("test", name)),
            ("🔄 Reconnect / refresh its login (OAuth remotes)", lambda: act("reconnect", name)),
            ("🏷 Rename it (updates your jobs)", lambda: act("rename", name)),
            ("📑 Copy it under a new name", lambda: act("copy", name)),
            ("‹ Back", self._rclone_menu)])

    @work(thread=True, group="rclone-test")
    def _rclone_test_worker(self, name: str) -> None:
        rc, out = _run_quiet(["rclone", "lsf", "--max-depth", "1", f"{name}:"], timeout=90)
        items = [ln for ln in out.splitlines() if ln.strip()] if rc == 0 else []
        shown = "\n".join("  📁 " + i if i.endswith("/") else "  📄 " + i for i in items[:60]) + \
            (f"\n  … and {len(items) - 60} more" if len(items) > 60 else "")
        self.call_from_thread(self._show_text, f"{'✅' if rc == 0 else '❌'} {name}:",
                              (f"✅ It works — rclone logged in and read the top level of {name}:\n\n"
                               + (f"What's there (📁 folders end in /):\n{shown}" if items else
                                  "It's empty — nothing saved there yet. That's normal for a new remote.")
                               + "\n\n📂 Browse Selected Remote… on the Remotes page looks inside." if rc == 0
                               else f"rclone couldn't list {name}:\n\n{out.strip()[-1500:]}"))

    def _remote_users(self, name: str) -> list[str]:
        name, others = name.rstrip(":"), [r["name"] for r in self.remotes_list]
        out = []
        for key, word in (("mounts", "mount"), ("syncs", "sync"), ("restic_jobs", "restic"), ("backup_jobs", None),
                          ("backrest_jobs", "Backrest")):
            for j in self.state.get(key, []):
                if job_with_remote((word or j.get("engine", "borg")).lower(), j, name, name + "-", others) != j:
                    out.append(f"{word or j.get('engine', 'borg')} {j.get('label') or j.get('name') or j.get('id')}")
        for j in self.state.get("cfgbak_jobs", []):
            if any(d.get("source", "").rstrip(":") == name.rstrip(":") for d in j.get("dests", [])):
                out.append(f"config backup {j.get('name')}")
        return out

    def _rclone_rename_copy(self, name: str, how: str) -> None:
        names = {r["name"].rstrip(":") for r in self.remotes_list}
        deps = find_remote_dependents(self.state, f"{name}:")
        n_deps = sum(len(v) for v in deps.values() if isinstance(v, list))
        fields = [{"kind": "input", "id": "new", "label": f"New name for {'the copy of ' if how == 'copy' else ''}{name}:",
                   "value": f"{name}-copy" if how == "copy" else ""}]
        uses = self._remote_users(name)
        br_confs = br_confs_with_remote(self.state, name) if how == "rename" else {}
        if br_confs:
            plans = sorted({p for v in br_confs.values() for p in v})
            fields.append({"kind": "checkbox", "id": "also_br", "value": True,
                           "label": f"Also rename it in the rclone config your Backrest plan(s) use "
                                    f"({', '.join(plans)}): {', '.join(br_confs)}"})
            fields.append({"kind": "note", "value": "[dim]If the Backrest container still runs, it reads that file too "
                                                    "— its own plans would need the new name. Untick to leave "
                                                    "Backrest's file as it is.[/dim]"})
        if how == "rename" and (n_deps or uses):
            fields.append({"kind": "note", "value": f"Used by: {', '.join(uses) or f'{n_deps} item(s)'}."})
            fields.append({"kind": "checkbox", "id": "carry", "value": True,
                           "label": "Update all of them to the new name (mounts, sync jobs, backup jobs and their "
                                    "scripts) so they keep working"})

        def validate(v: dict) -> str | None:
            n = v["new"].strip()
            if not re.fullmatch(r"[\w.@-][\w .@-]*", n) or n.endswith(" "):
                return "Use letters, digits, _ - . @ (and spaces inside)."
            return f"A remote named '{n}' already exists." if n in names else None

        def go(v: dict | None) -> None:
            if not v:
                return
            new = v["new"].strip()
            carry = how == "rename" and v.get("carry", False)
            if carry and any(job_with_remote("backrest", j, name, name + "-", names) != j
                             for j in self.state.get("backrest_jobs", [])) and not self._prime_sudo():
                self.set_status("Rename cancelled — the Backrest plans that use this remote need your sudo password.")
                return
            cok, out = rclone_conf_rename(str(rclone_config_path()), name, new, copy=how == "copy")
            rc = 0 if cok else 1
            self._rclone_after_change(names | {new}, scan=False)
            if rc != 0:
                self._result(f"{'Rename' if how == 'rename' else 'Copy'} {name}:", False,
                             f"Couldn't {how} it: {out}")
                return
            also: set[str] = set()
            br_msgs: list[str] = []
            if v.get("also_br") and br_confs:
                if not self._prime_sudo():
                    br_msgs.append("⚠️ Backrest's rclone config: no sudo password — not renamed there")
                else:
                    for conf in br_confs:
                        bok, bmsg = rclone_conf_rename(conf, name, new, sudo=os.geteuid() != 0)
                        if bok:
                            also.add(conf)
                            br_msgs.append(f"✅ renamed in {conf}")
                        else:
                            br_msgs.append(f"❌ {conf}: {bmsg}")
            if not carry:      # (unticked: only what was asked for, also when it was renamed in Backrest's config)
                self._result(f"{'Renamed' if how == 'rename' else 'Copied'} {name}:", not any(x.startswith("❌") for x in br_msgs),
                             f"{'Renamed' if how == 'rename' else 'Copied'} {name}: → {new}:" + "".join("\n" + x for x in br_msgs) +
                             ("\n\nNothing else used it." if how == "rename" and not uses else ""))
                return
            self.set_status(f"✅ Renamed {name} → {new}. Updating everything that uses it…")
            self.notify(f"Renamed {name}: → {new}: — updating everything that uses it…", title="Rename", timeout=6)

            def work_() -> None:
                rep_ = br_msgs + rename_remote_everywhere(self.state, name, new, os.geteuid() == 0 or subprocess.run(
                    ["sudo", "-n", "true"], capture_output=True).returncode == 0, also)
                log_activity("Remote", f"rclone remote '{name}' renamed to '{new}'", "\n".join(rep_))
                self.call_from_thread(save_state, self.state)
                self.call_from_thread(self.refresh_all)
                bad = any(x.startswith(("❌", "⚠️")) for x in rep_)
                self.call_from_thread(self._result, f"Renamed {name}: → {new}:", not bad,
                                      f"Renamed {name}: → {new}:" + (" — some items need attention." if bad else
                                                                     " and updated everything that uses it.")
                                      + "\n\n" + ("\n".join(rep_) or "Nothing else used this remote."))

            self.run_worker(work_, thread=True, group="remote-rename", exclusive=True)

        self.push_screen(FormModal(f"{'🏷 Rename' if how == 'rename' else '📑 Copy'} {name}", fields,
                                   "Rename" if how == "rename" else "Copy", "primary", validate), go)

    def _rclone_new(self) -> None:
        provs = rclone_providers()
        if not provs:
            self._show_text("Can't read rclone's backend list", "`rclone config providers` gave nothing back — use "
                                                                 "the classic rclone config instead.")
            return
        by_name = {p["Name"]: p for p in provs}
        common = [n for n in RCLONE_COMMON_BACKENDS if n in by_name]
        rest = sorted(n for n in by_name if n not in common)
        opts = [(f"{n} — {(by_name[n].get('Description') or '')[:60]}", n) for n in common + rest]
        names = {r["name"].rstrip(":") for r in self.remotes_list}
        fields = [
            {"kind": "input", "id": "name", "label": "Name for the new remote (e.g. gdrive, nas, b2-backups):",
             "value": ""},
            {"kind": "select", "id": "type", "label": "Storage type:", "options": opts, "value": common[0] if common else rest[0]},
        ]

        def validate(v: dict) -> str | None:
            n = v["name"].strip()
            if not re.fullmatch(r"[\w.@-][\w .@-]*", n or "") or n.endswith(" "):
                return "Use letters, digits, _ - . @ for the name."
            return f"A remote named '{n}' already exists." if n in names else None

        def step2(v: dict | None) -> None:
            if not v:
                return
            b = by_name[v["type"]]
            prov_opt = next((o for o in b.get("Options", []) if o.get("Name") == "provider" and o.get("Examples")), None)
            if prov_opt:
                popts = [(f"{e['Value']} — {(e.get('Help') or '').splitlines()[0][:60]}", e["Value"])
                         for e in prov_opt["Examples"]]
                self.push_screen(FormModal(f"☁️ {v['type']} provider", [
                    {"kind": "select", "id": "provider", "label": "Provider:", "options": popts,
                     "value": popts[0][1]}], "Next ›", "primary"),
                    lambda pv: self._rclone_options_form(v["name"].strip(), b, pv["provider"], None) if pv else None)
            else:
                self._rclone_options_form(v["name"].strip(), b, "", None)

        self.push_screen(FormModal("➕ New rclone remote", fields, "Next ›", "primary", validate), step2)

    def _rclone_options_form(self, name: str, backend: dict, provider: str, current: dict | None,
                             advanced_args: list[str] | None = None) -> None:
        editing = current is not None
        oauth = any(o.get("Name") == "token" for o in backend.get("Options", []))
        fields = rclone_option_fields(backend, provider, False, current)
        head: list[dict] = [{"kind": "note", "value": f"[bold]{name}[/bold] — {backend['Name']}"
                                                      + (f" ({provider})" if provider else "")
                                                      + ". Leave fields blank for rclone's defaults."}]
        tail: list[dict] = [{"kind": "checkbox", "id": "_adv", "value": False,
                             "label": "Show advanced options next"}]
        if oauth and not editing:
            remote_session = bool(os.environ.get("SSH_CONNECTION")) and not os.environ.get("DISPLAY")
            tail.append({"kind": "checkbox", "id": "_local", "value": not remote_session,
                         "label": "This computer has a web browser for the login — untick on a server / SSH session "
                                  "(rclone then tells you how to log in from another computer)"})
            head.append({"kind": "note", "value": "[dim]This storage logs in through your browser: after you press "
                                                  "Create, rclone opens the login page (in the terminal you'll see "
                                                  "what to do).[/dim]"})
        if backend.get("Name") == "sftp":
            head += self._sftp_host_picker(fields)
        all_fields = head + fields + tail

        def go(v: dict | None) -> None:
            if v is None:
                return
            args = (advanced_args or []) + rclone_collect(fields, v, current)
            if provider and not editing:
                args = [f"provider={provider}"] + args
            if v.get("_adv"):
                adv = rclone_option_fields(backend, provider, True, current)
                if adv:
                    def adv_done(av: dict | None) -> None:
                        if av is None:
                            return
                        self._rclone_save(name, backend, args + rclone_collect(adv, av, current), editing,
                                          oauth and not editing, v.get("_local", True))
                    self.push_screen(FormModal(f"⚙️ Advanced options — {name}", adv, "Save", "success"), adv_done)
                    return
            self._rclone_save(name, backend, args, editing, oauth and not editing, v.get("_local", True))

        self.push_screen(FormModal(("✏️ Edit " if editing else "➕ New remote: ") + name, all_fields,
                                   "Save" if editing else "Create", "success"), go)

    def _sftp_host_picker(self, fields: list[dict]) -> list[dict]:
        """A drop-down of the SSH hosts this computer knows (SSH page + ~/.ssh/config): picking one fills in host,
        user, port and key_file below — which stay editable, and 'type it in' leaves them as they are."""
        ids = {f["id"] for f in fields}
        seen: set[tuple] = set()
        opts: list[tuple[str, str]] = [("— type the host in below —", "")]
        fill: dict[str, dict] = {}
        known = [dict(h, _from="SSH page") for h in self.state.get("ssh_hosts", [])]
        try:
            known += [dict(h, _from="~/.ssh/config") for h in ssh_config_hosts()]
        except Exception:
            pass
        for h in known:
            host = h.get("host") or h.get("alias") or ""
            key = (h.get("user", ""), host, str(h.get("port") or "22"))
            if not host or key in seen:
                continue
            seen.add(key)
            val = str(len(opts))
            who = f"{h['user']}@{host}" if h.get("user") else host
            port = str(h.get("port") or "22")
            opts.append((f"{who}{'' if port == '22' else ':' + port}  ({h['_from']})", val))
            vals = {"o-host": host, "o-user": h.get("user", ""), "o-port": "" if port == "22" else port}
            if h.get("key_file"):
                kf = os.path.expanduser(h["key_file"])
                vals["o-key_file"] = "~" + kf[len(str(HOME)):] if kf.startswith(str(HOME) + "/") else kf
            fill[val] = {k: v for k, v in vals.items() if k in ids}
        if len(opts) == 1:
            return [{"kind": "note", "value": "[dim]Tip: hosts you set up on the SSH page (➕ Add Host) "
                                              "can be picked from a list here.[/dim]"}]
        return [{"kind": "select", "id": "_sshhost", "label": "Pick a host you've already set up (fills in host, "
                                                               "user, port and key_file — or type them below):",
                 "options": opts, "value": "", "fill": fill}]

    def _rclone_save(self, name: str, backend: dict, args: list[str], editing: bool, oauth: bool,
                     has_browser: bool) -> None:
        before = {r["name"].rstrip(":") for r in self.remotes_list}
        if editing:
            if not args:
                self.set_status("Nothing changed.")
                return
            fh_keep(rclone_config_path(), f"before changing the rclone remote {name}:")
            all_args = list(args)
            args, secret = rclone_secret_args(args, backend)   # passwords and keys: into the file, not on argv
            if secret and rclone_conf_encrypted(rclone_config_path().read_text(errors="replace")
                                                if rclone_config_path().is_file() else ""):
                self.set_status("Your rclone config is encrypted: rclone changes the remote itself (its secret "
                                "settings are briefly on its command line).")
                args, secret = all_args, {}
            rc, out = 0, ""
            if secret:
                ok, out = rclone_conf_put(name, secret)
                rc = 0 if ok else 1
            if rc == 0 and args:
                rc, out = _run_quiet(["rclone", "config", "update", name, *args, "--non-interactive"], timeout=120)
                if rc != 0 and "unknown flag" in out:
                    rc, out = _run_quiet(["rclone", "config", "update", name, *args], timeout=120)
            self._rclone_after_change(before)
            users = self._remote_users(name)
            self._result(f"Remote {name}:", rc == 0,
                         (f"Saved the changes to {name}:." + (
                             f"\n\nUsed by: {', '.join(users)}.\nJobs pick the change up on their next run; a mount "
                             "of it picks it up after a restart (Mounts → Start / Restart)." if users else ""))
                         if rc == 0 else f"rclone couldn't save the changes:\n\n{out.strip()[-1500:]}")
            return
        fh_keep(rclone_config_path(), f"before adding the rclone remote {name}:")
        # passwords, keys and client secrets go into the file first (never on argv); rclone adds the rest. `config
        # update` keeps what's in the file (`create` would wipe it) and still runs an OAuth sign-in
        all_args = list(args)
        args, secret = rclone_secret_args(args, backend)
        if secret and rclone_conf_encrypted(rclone_config_path().read_text(errors="replace")
                                                     if rclone_config_path().is_file() else ""):
            # (an encrypted config can't be written to directly: rclone writes it, asking for its password — the
            # client secret is then briefly on rclone's command line)
            self.set_status("Your rclone config is encrypted: rclone adds the remote itself (its secret settings "
                            "are briefly on its command line).")
            args, secret = all_args, {}
        conf = rclone_config_path().read_text(errors="replace") if rclone_config_path().is_file() else ""
        # (only a remote this makes may be taken out again: never one that was there, nor when an encrypted config can't tell)
        fresh = name not in before and not rclone_conf_encrypted(conf) and f"[{name}]" not in (ln.strip() for ln in conf.splitlines())
        if secret:
            ok, err = rclone_conf_put(name, secret, rtype=backend["Name"])
            if not ok:
                self._result(f"New remote {name}:", False, err)
                return
            cmd = ["rclone", "config", "update", name, *args] if (args or oauth) else ["true"]
        else:
            cmd = ["rclone", "config", "create", name, backend["Name"], *args]
        if oauth and not has_browser:
            cmd.append("config_is_local=false")
        hide = {o["Name"] for o in backend.get("Options", []) if o.get("IsPassword") or o.get("Sensitive")}
        shown = [a.split("=", 1)[0] + "=******" if "=" in a and (a.split("=", 1)[0] in hide or
                                                                Redactor.secret_name(a.split("=", 1)[0])) else a
                 for a in cmd]
        with self.suspend():
            print(f"\n>>> {shlex.join(shown)}\n", flush=True)
            rc = subprocess.run(cmd).returncode
            if rc == 0 and oauth and not has_browser and not rclone_signed_in(name):
                print("\nNo browser on this screen, so nobody signed in yet. Answer 'n' to \"Use web browser to automatically "
                      "authenticate\": rclone shows a line to run on a computer that has one, and asks for what it prints.\n", flush=True)
                subprocess.run(["rclone", "config", "reconnect", f"{name}:"])
                if not rclone_signed_in(name):
                    print(f"\n⚠️ '{name}' is made, but not signed in: backups to it fail until you do "
                          f"(rclone config reconnect {name}:).")
            if rc == 0:
                print(f"\n✅ Remote '{name}' created.")
            else:
                print(f"\n!!! rclone config create failed (exit {rc}).")
            try:
                input("\nPress Enter to return to backupmanager… ")
            except EOFError:
                pass
        if rc != 0:
            # (its first half is in the config by now: taken out again, so nothing half-made is offered for a job)
            gone = fresh and _run_quiet(["rclone", "config", "delete", name], timeout=30)[0] == 0
            self._result(f"New remote {name}:", False, f"rclone config create failed (exit {rc}) — see the terminal output; " +
                         ("nothing was added." if gone else f"{name}: may be half made: remove it on this page before you try again."))
            self._rclone_after_change(before, scan=False)
            return
        self.notify(f"Remote {name}: created.", title="rclone", timeout=8)
        if backend.get("Name") in CRYPT_SKIP_TYPES:
            self._rclone_after_change(before)
            return
        # One question at a time: first "add encryption?", then "look for existing backups?" — never stacked
        self._rclone_after_change(before, scan=False)
        self.set_status(f"Added remote {name}:")
        self.set_timer(0.5, lambda: self._crypt_offer_after_new_remote(
            name, then=lambda: self._offer_backup_scan([f"{name}:"])))

    def _rclone_edit(self, name: str) -> None:
        dump = rclone_config_dump()
        cur = dump.get(name)
        if not cur:
            self._show_text("Remote not found", f"rclone doesn't know a remote called {name}.")
            return
        backend = next((p for p in rclone_providers() if p["Name"] == cur.get("type")), None)
        if not backend:
            self._show_text("Unknown type", f"{name} is of type {cur.get('type')}, which this rclone doesn't list — "
                                           "use the classic rclone config.")
            return
        self._rclone_options_form(name, backend, cur.get("provider", ""), cur)

    def _show_remote_usage(self) -> None:
        """The expanded view of the 'Used In' column: what is mounted where, what syncs where and how."""
        try:
            t = self.query_one("#remotes-table", DataTable)
            box = self.query_one("#remote-usage", TextArea)
        except Exception:
            return
        rems = getattr(self, "remotes_list", [])
        if t.cursor_row is None or not (0 <= t.cursor_row < len(rems)):
            return
        r = rems[t.cursor_row]
        deps = find_remote_dependents(self.state, r["name"])
        lines = [f"{r['name']}  ({r['type']})", ""]
        lines.append(f"📁 Mounts ({len(deps['mounts'])})")
        for m in deps["mounts"]:
            unit = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
            active = run_systemctl_user("is-active", unit)[1].strip() == "active"
            lines.append(f"   {'🟢 mounted' if active else '⚪ not mounted'}  {m.get('remote', '')}  →  "
                         f"{m.get('mount_point', '?')}   ({unit})")
        if not deps["mounts"]:
            lines.append("   none")
        lines.append("")
        lines.append(f"🔁 Sync jobs ({len(deps['syncs'])})")
        for _, j in deps["syncs"]:
            prefix = deps["remote"]
            here_is_src = _spec_uses_remote(j.get("source", ""), prefix, "sync")
            arrow = {"bisync": "⇄", "copy": "⇢"}.get(j.get("mode"), "→")
            runs = SYNC_TRIGGER_SHORT.get(j.get("trigger", "manual"), "manual")
            lines.append(f"   {j.get('label') or j['id']}:  {j['source']}  {arrow}  {j['dest']}")
            lines.append(f"      {sync_tool_label(j)} · this remote is {'Path 1 (source)' if here_is_src else 'Path 2'} "
                         f"· runs: {runs} · {sync_job_status(j)} · last: {sync_last_run(j)}")
        if not deps["syncs"]:
            lines.append("   none")
        lines.append("")
        backups = [(f"Restic '{b.get('name')}'", b.get("repo", "")) for b in deps["restic"]] + \
                  [(f"{BACKUP_ENGINES.get(b.get('engine'), {}).get('label', 'Backup')} '{b.get('name')}'", b.get("repo", ""))
                   for b in deps["backups"]] + \
                  [(f"Backrest plan '{b.get('plan_id') or b.get('name')}'", _no_login(b.get("uri") or "")) for b in deps["backrest"]] + \
                  [(f"Config backup '{b.get('name')}'", deps["remote"]) for b in deps["cfgbak"]]
        lines.append(f"💾 Backups stored here ({len(backups)})")
        lines += [f"   {name}  →  {repo}" for name, repo in backups] or ["   none"]
        box.load_text("\n".join(lines))

    def _maybe_auto_check_tools(self) -> None:
        if not self.state.get("tool_update_check", True):
            return
        if 0 <= time.time() - float(self.state.get("last_tool_check") or 0) < TOOL_CHECK_INTERVAL:   # (a time still to come: the clock was wrong)
            return
        self._tool_check_worker(False)

    def _start_tool_check(self, manual: bool) -> None:
        self.tool_checking = True
        self.tool_progress = "Checking…"
        if self.current_view == "view-toolupdates":
            self.refresh_toolupdates_page()
        if manual:
            self.notify("Checking tool versions… this can take a minute (package manager + GitHub).",
                        title="Tool Updates", timeout=5)
        self._tool_check_worker(manual)

    @work(thread=True, exclusive=True, group="tool-check")
    def _tool_check_worker(self, manual: bool) -> None:
        def progress(msg: str) -> None:
            self.tool_progress = msg
            if self.current_view == "view-toolupdates":
                self.call_from_thread(self.refresh_toolupdates_page)

        try:
            report = tool_update_report(self.state, getattr(self, "remotes_list", []), progress)
        except Exception as e:  # noqa: BLE001 — a broken package manager must not kill the app
            report = {"rows": [], "family": distro_family(), "pm": None, "distro": distro_name(),
                      "checked": int(time.time()), "lists_age": None, "error": str(e)}
        self.call_from_thread(self._tool_checked, report, manual)

    def _tool_checked(self, report: dict, manual: bool) -> None:
        self.tool_checking = False
        self.tool_report = report
        self.state["last_tool_check"] = report["checked"]
        save_state(self.state)
        if self.current_view == "view-toolupdates":
            self.refresh_toolupdates_page()
        if report.get("error"):
            self.set_status(f"⚠️ Tool check failed: {report['error']}")
            return
        ups = [r["label"] for r in report["rows"] if r.get("update") and not r.get("blocked")]
        warns = [r["label"] for r in report["rows"] if r["severity"] >= 2]
        msg = (f"Tool Updates: {len(ups)} update(s)" + (f" ({', '.join(ups)})" if ups else "")
               + (f", ⚠️ needs attention: {', '.join(warns)}" if warns else ""))
        self.set_status(("⬆️ " if ups or warns else "✅ ") + msg + ("" if ups or warns else " — all current."))
        if manual or ups or warns:
            self.notify(msg + ("" if manual else " — System → Tool Updates."), title="Tool Updates",
                        severity="warning" if warns else "information", timeout=8 if manual else 12)

    def _handle_toolupdates_button(self, bid: str) -> bool:
        if not bid.startswith("btn-tu-"):
            return False
        if bid == "btn-tu-check":
            self._start_tool_check(True)
        elif bid == "btn-tu-details":
            r = self._tu_selected()
            if not r:
                self.set_status("Press 🔄 Check Now first, then pick a tool.")
            else:
                self.push_screen(ResticSnapshotsModal(f"{r['label']}: details & warnings", self._tu_notes_text(r)))
        elif bid == "btn-tu-refresh":
            self._tu_refresh_lists()
        elif bid in ("btn-tu-update", "btn-tu-update-all"):
            rep = getattr(self, "tool_report", None)
            if not rep:
                self.set_status("Press 🔄 Check Now first.")
                return True
            if bid == "btn-tu-update":
                r = self._tu_selected()
                rows = [r] if r else []
            else:
                rows = [r for r in rep["rows"] if r.get("update")]
            self._tu_confirm_update(rows, rep)
        return True

    def _tu_refresh_lists(self) -> None:
        pm, _ = detect_package_manager()
        cmd = {"apt": ["sudo", "apt-get", "update"], "dnf": ["sudo", "dnf", "makecache"],
               "zypper": ["sudo", "zypper", "refresh"], "apk": ["sudo", "apk", "update"]}.get(pm or "")
        if pm == "pacman":
            self.notify("On Arch, refreshing the databases on their own (pacman -Sy) leads to partial upgrades. "
                        "Install pacman-contrib: its `checkupdates` gives current versions safely.",
                        title="Tool Updates", severity="warning", timeout=12)
            return
        if not cmd:
            self.set_status("No supported package manager found.")
            return
        with self.suspend():
            run_admin_steps([cmd])
            try:
                input("\nPress Enter to return to backupmanager… ")
            except EOFError:
                pass
        self._start_tool_check(True)

    def _tu_confirm_update(self, rows: list[dict], rep: dict) -> None:
        upstream_rclone = False
        actionable = [r for r in rows if r.get("update")]
        rc_row = next((r for r in rows if r["id"] == "rclone"), None)
        if rc_row and rc_row["kind"] == "pkg" and rc_row["severity"] >= 2 and "upstream" in rc_row["status"]:
            upstream_rclone = bool(rclone_upstream_package_steps(rep["family"]))
        if not actionable and not upstream_rclone:
            r = rows[0] if len(rows) == 1 else None
            self.set_status(f"Nothing to update for {r['label']}: {r['status']}" if r
                            else "Nothing to update — everything is current for your distro.")
            return
        plan_rows = actionable + ([r for r in rep["rows"] if r.get("blocked") and r not in actionable]
                                  if rep["pm"] == "pacman" else [])
        steps, notes = tool_update_plan(plan_rows, rep["family"], rep["pm"], upstream_rclone)
        if not steps:
            self.notify(" ".join(notes) or "Nothing can be updated automatically here.", title="Tool Updates",
                        severity="warning", timeout=12)
            return
        warn_lines = []
        # pacman -Syu updates everything (kernel and ZFS included), so every tool's warnings apply.
        for r in (rep["rows"] if rep["pm"] == "pacman" and any(c[:3] == ["sudo", "pacman", "-Syu"] for c in steps)
                  else rows):
            for sev, text in r["notes"]:
                if sev in ("block", "warn"):
                    warn_lines.append(f"{'⛔' if sev == 'block' else '⚠️'} [bold]{r['label']}:[/bold] {text}")
        body = ("These commands run in the terminal, in this order:\n\n[cyan]"
                + "\n".join(shlex.join(c) for c in steps) + "[/cyan]")
        if notes:
            body += "\n\n" + "\n".join(f"• {n}" for n in notes)
        if warn_lines:
            body += "\n\n[bold]Before you go ahead:[/bold]\n" + "\n".join(warn_lines)
        names = ", ".join(r["label"] for r in actionable if not r.get("blocked")) or "rclone"

        def go() -> None:
            with self.suspend():
                ok = run_admin_steps(steps)
                try:
                    input("\nPress Enter to return to backupmanager… ")
                except EOFError:
                    pass
            self.set_status(("✅ Update finished" if ok else "⚠️ Update stopped early") + " — re-checking versions…")
            touched = {r["id"] for r in actionable} | ({"rclone"} if upstream_rclone else set())
            self._start_tool_check(False)
            if ok and touched & {"rclone", "fuse"}:
                self._tu_offer_restarts()
            if ok and "zfs" in touched:
                self.notify("ZFS was updated: reboot so the kernel module matches the tools. Don't run "
                            "`zpool upgrade` on boot pools.", title="Tool Updates", severity="warning", timeout=20)

        self._confirm(f"⬆ Update {names}?", body, "Run Update", go, variant="warning")

    def _tu_offer_restarts(self) -> None:
        mounts = [m["unit_name"] for m in self.state.get("mounts", []) if m.get("unit_name")]
        rt = [sync_unit_name(j) for j in self.state.get("syncs", []) if j.get("trigger") == "realtime"]
        active = [u for u in mounts + rt if run_systemctl_user("is-active", u)[1].strip() == "active"]
        if not active:
            return

        def go() -> None:
            failed = [u for u in active if not run_systemctl_user("restart", u)[0]]
            self.refresh_all()
            self.set_status(f"🔄 Restarted {len(active) - len(failed)} service(s) on the new rclone"
                            + (f"; ⚠️ failed: {', '.join(failed)}" if failed else "."))

        self._confirm("Restart rclone mounts & real-time syncs?",
                      "They're still running the old rclone. Restarting picks up the new version:\n\n"
                      + "\n".join(f"• {u}" for u in active)
                      + "\n\n[yellow]Programs with files open on a mount may see errors while it restarts.[/yellow]",
                      "Restart Now", go, variant="warning")

