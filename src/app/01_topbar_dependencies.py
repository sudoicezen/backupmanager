    # --- dependency indicator (top bar) ---
    def _view_label(self, view_id: str) -> str:
        return dict((v, label) for items in CATEGORY_UTILITIES.values() for label, v in items).get(view_id, view_id)

    def _dependency_report(self, view_id: str | None = None) -> dict:
        """Core requirements + the given page's tools, plus system warnings."""
        view_id = view_id or self.current_view
        dep_ids = list(dict.fromkeys(STARTUP_DEPS + self._deps_for_view(view_id)))
        scan = scan_dependencies(dep_ids=dep_ids)
        if self._core_env_problems is None:
            self._core_env_problems = check_runtime_environment(None)
        env = list(dict.fromkeys(self._core_env_problems + check_runtime_environment(view_id)))
        return {
            "view": view_id,
            "label": f"{self._view_label(view_id)} (+ core requirements)",
            "dep_ids": dep_ids,
            "missing": [d for d in scan if not d["installed"]],
            "outdated": [d for d in scan if d["installed"] and d["outdated"]],
            "env": env,
        }

    def update_dependency_indicator(self, view_id: str | None = None) -> dict:
        report = self._dependency_report(view_id)
        self._dep_report = report
        try:
            btn = self.query_one("#btn-check-current-deps", Button)
        except Exception:      # the page is being built or torn down
            return report
        for cls in ("dep-ok", "dep-warn", "dep-flash-red", "dep-flash-yellow"):
            btn.remove_class(cls)
        n_bad = len(report["missing"]) + len(report["outdated"])
        if report["missing"]:
            btn.label = f"❗ {len(report['missing'])} Missing Dependenc{'y' if len(report['missing']) == 1 else 'ies'}"
        elif report["outdated"]:
            btn.label = f"❗ {len(report['outdated'])} Unsupported Version{'s' if len(report['outdated']) > 1 else ''}"
        elif report["env"]:
            btn.label = f"❗ {len(report['env'])} System Warning{'s' if len(report['env']) > 1 else ''}"
            btn.add_class("dep-warn")
        else:
            btn.label = "✅ Dependencies OK"
            btn.add_class("dep-ok")
        self._dep_flashing = n_bad > 0
        if self._dep_flashing:
            btn.add_class("dep-flash-red")
        return report

    def _flash_dependency_indicator(self) -> None:
        if not self._dep_flashing:
            return
        try:
            btn = self.query_one("#btn-check-current-deps", Button)
        except Exception:      # the page is being built or torn down
            return
        # (steady, not blinking: blinking is hard on some eyes, and redraws the screen twice a second over SSH)
        btn.remove_class("dep-flash-yellow")
        btn.add_class("dep-flash-red")

    def show_dependency_report(self) -> None:
        """Indicator clicked: re-check everything for this page and show the details."""
        self._core_env_problems = None  # re-run the system checks too
        report = self.update_dependency_indicator()
        self._open_dependency_modal(report["dep_ids"], report["label"], report["missing"],
                                    report["outdated"], report["env"])

    def _open_dependency_modal(self, dep_ids, context_label: str, missing: list[dict],
                               outdated: list[dict], env_problems: list[str]) -> None:
        pm_name, install_prefix = detect_package_manager()

        def handle_install_choice(steps: list[list[str]] | None) -> None:
            if not steps:
                if missing:
                    self.set_status(f"⚠️ Not installed: {', '.join(m['id'] for m in missing)} "
                                    "(the flashing button in the top bar shows this again).")
                return
            with self.suspend():
                ok = run_admin_steps(steps)
                press_enter()
            post_scan = scan_dependencies(dep_ids=dep_ids)
            still_missing = [m["id"] for m in post_scan if not m["installed"]]
            self.refresh_all()
            self.update_dependency_indicator()
            if not still_missing and ok:
                self.set_status(f"✅ Installed all missing dependencies for {context_label}!")
            elif not still_missing:
                self.set_status(f"⚠️ Everything {context_label} needs is installed now, but a later step of the install didn't work: "
                                "see what it said in the terminal.")
            else:
                self.set_status(f"⚠️ Still missing for {context_label}: {', '.join(still_missing)}")

        self.push_screen(
            DependencyModal(missing, pm_name, install_prefix, context_label=context_label,
                            outdated=outdated, env_problems=env_problems),
            handle_install_choice,
        )

    def require_deps(self, view_id: str | None = None) -> bool:
        """Gate an action: re-scan right now and prompt if anything required is missing."""
        target = view_id or self.current_view
        dep_ids = self._deps_for_view(target)
        missing = [d for d in scan_dependencies(dep_ids=dep_ids) if not d["installed"]]
        if not missing:
            return True
        self.check_utility_dependencies(target, silent_if_ok=True, force_prompt=True)
        return False

    def _prime_sudo(self) -> bool:
        """Cache sudo credentials outside the TUI so helpers can use `sudo -n`.

        A plain `sudo` launched while Textual owns the terminal prompts invisibly and hangs.
        """
        if os.geteuid() == 0:
            return True
        if not shutil.which("sudo"):
            # (Debian installed with a root password has no sudo: say how to get it — never pretend it worked)
            self._show_text("🔐 sudo isn't installed",
                            "This needs root, through sudo — and sudo isn't installed here (Debian does that when a "
                            "root password was set during installation).\n\nAs root (su -), run:\n"
                            "    apt install sudo\n    adduser YOUR-USER sudo\n\nthen log out and back in, and "
                            "try again.")
            return False
        if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
            self._sudo_given_at = time.monotonic()
            return True
        with self.suspend():
            print("\n>>> Root privileges are needed for this operation.\n")
            if distro_family() == "suse":   # (older openSUSE installs set sudo to ask for root's own password)
                print("    (openSUSE may ask for the ROOT password here, not yours.)\n")
            ok = subprocess.run(["sudo", "-v"]).returncode == 0
        if ok:
            self._sudo_given_at = time.monotonic()
        return ok

    def _br_secret_copy_tick(self) -> None:
        """Your copy of root's files for imported plans (for the nightly config backup) kept current - only within ten minutes
        of the app having been given your password: it never asks, and never tries sudo on its own (each try is logged).
        Only for a config backup that holds passwords (nothing else reads the copy), and after a failed try not again for
        ten minutes."""
        now = time.monotonic()
        if not self.state.get("backrest_jobs") or now - getattr(self, "_sudo_given_at", -1e9) > 600 \
                or now - getattr(self, "_br_secret_copy_failed_at", -1e9) < 600 \
                or not any("secrets" in (j.get("cats") or []) for j in self.state.get("cfgbak_jobs", [])) \
                or br_secret_copy_fresh():
            return
        self._br_secret_copy_work()

    @work(thread=True, exclusive=True, group="br-secret-copy")
    def _br_secret_copy_work(self) -> None:
        if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
            ok, msg = br_secret_copy_refresh()
            if not ok:
                self._br_secret_copy_failed_at = time.monotonic()
                debug_swallowed(f"br_secret_copy_refresh: {msg}")

    def refresh_zfs_tables(self) -> None:
        zpt = self.query_one("#zfs-pools-table", DataTable)
        zdt = self.query_one("#zfs-datasets-table", DataTable)
        zpt.clear()
        zdt.clear()

        data = scan_zfs_pools_and_datasets()
        self.zfs_pools = data["pools"]
        self.zfs_datasets = data["datasets"]
        self.query_one("#zfs-pools-label", Label).update(
            "ZFS Pools — Enter on one: status, snapshots, replicate, scrub, replace a disk:" if self.zfs_pools else
            "ZFS Pools — none yet: 🗄 New Pool… makes one from free disks (📥 Import brings in an existing one).")

        for p in self.zfs_pools:
            h = p["health"]
            state = h if h == "ONLINE" else f"⚠️ {h} — disk missing or failing (🩺 Status / 🧹 Remove)"
            if p.get("locked"):
                state += "  ·  🔒 locked: " + ", ".join(p["locked"]) + " (🔓 Unlock)"
            zpt.add_row(p["name"], p["size"], p["alloc"], p["free"], state)

        for d in self.zfs_datasets:
            sz_col = d["volblocksize"] if d["type"] == "volume" else d["recordsize"]
            zdt.add_row(
                d["name"],
                d["type"],
                d["used"],
                d["avail"],
                d["mountpoint"],
                d["compression"],
                sz_col,
            )

    def refresh_btrfs_tables(self) -> None:
        bft = self.query_one("#btrfs-fs-table", DataTable)
        bst = self.query_one("#btrfs-subvols-table", DataTable)
        bft.clear()
        bst.clear()

        data = scan_btrfs_filesystems_and_subvolumes()
        self.btrfs_filesystems = data["filesystems"]
        self.btrfs_subvolumes = data["subvolumes"]
        self.btrfs_mounts = data.get("mounts", [])

        for f in self.btrfs_filesystems:
            bft.add_row(f["uuid"], f["total"], f["used"], f["devices"])
        self.query_one("#btrfs-fs-label", Label).update(
            "Btrfs Filesystems — Enter on one: snapshots, scrub schedule, new subvolume:" if self.btrfs_filesystems else
            "Btrfs Filesystems — none yet: 🌳 New Btrfs Filesystem… makes one from a free disk.")

        for sv in self.btrfs_subvolumes:
            bst.add_row(
                sv["id"],
                sv["parent_id"],
                sv["path"],
                sv["mountpoint"],
                sv["root_mount"],
            )

    def _btrfs_subvol_path(self, sv: dict) -> str:
        """Where a subvolume is reachable on disk.

        `sv["path"]` is relative to the filesystem's top level, but root_mount may itself be
        a subvolume (e.g. / mounted with subvol=/@), so strip that prefix before joining.
        """
        if sv["mountpoint"] != "-":
            return sv["mountpoint"]
        # (of every place this filesystem is mounted, the one nearest to it: with the usual @ on / and @home on /home,
        # "@home/.snapshots/1" became /@home/.snapshots/1 — and Delete ran on a path like that)
        root = next((m for m in self.btrfs_mounts if m["mountpoint"] == sv["root_mount"]), None)
        rel, best = sv["path"].strip("/"), None
        for m in self.btrfs_mounts:
            if m is not root and (root is None or (m.get("uuid") or m.get("device")) != (root.get("uuid") or root.get("device"))):
                continue
            sub = str(m.get("subvol") or "/").strip("/")
            if (not sub or rel == sub or rel.startswith(sub + "/")) and (best is None or len(sub) > len(best[0])):
                best = (sub, m["mountpoint"])
        if best is None:
            return "" if root else str(Path(sv["root_mount"]) / rel)     # ("": not reachable here — nothing to act on)
        return str(Path(best[1]) / rel[len(best[0]):].lstrip("/"))

    def _execute_stale_mount_fix(self, report: dict, quiet_startup: bool = False, left: int = 0) -> None:
        """left: mounts that look stuck too, but aren't touched at start-up by themselves (only said)."""
        sys_units = report.get("conflicting_system_units", [])
        issues = report.get("issues", [])

        units_left = ""
        if sys_units:
            with self.suspend():
                print(f"\n>>> Disabling conflicting system-level units: {', '.join(sys_units)}\n")
                if subprocess.run(["sudo", "systemctl", "disable", "--now", *sys_units]).returncode != 0:
                    units_left = f"⚠️ Not turned off, so still in the way: {', '.join(sys_units)}. Run the fix again and give your sudo password."
                press_enter("\nPress Enter to continue cleaning stale mounts in Backup Manager...")

        unmount_targets = list(dict.fromkeys(iss["mount_point"] for iss in issues))
        services_to_restart = list(
            dict.fromkeys(iss["service"] for iss in issues if iss.get("restart_user_unit"))
        )

        for svc in services_to_restart:
            run_systemctl_user("stop", svc)

        failed_unmounts = []
        for mp in unmount_targets:
            ok, msg = unmount_path_lazy(mp)
            if not ok:
                failed_unmounts.append(msg)

        not_started = []
        if services_to_restart:
            run_systemctl_user("reset-failed")
        for svc in services_to_restart:
            ok, msg = run_systemctl_user("restart", svc)
            if not ok:
                not_started.append(f"{svc} ({(msg.splitlines() or ['no reason given'])[-1]})")

        self.refresh_all()
        if self.log_streaming:
            self.restart_log_stream()

        prefix = "🔄 Startup auto-fix: " if quiet_startup else "✅ "
        also = f" ⚠️ {left} more mount(s) look stuck and weren't touched: ⚠️ Scan & Fix Stale Mounts shows them." if left else ""
        also += " " + units_left if units_left else ""
        if not_started:
            self.set_status(f"⚠️ {len(not_started)} mount(s) didn't start again and aren't mounted now: {'; '.join(not_started)}. "
                            "Start them on the Mounts page." + (f" {failed_unmounts[0]}" if failed_unmounts else "") + also)
        elif failed_unmounts:
            self.set_status(f"⚠️ Partial cleanup: {failed_unmounts[0]}" + also)
        elif unmount_targets:
            self.set_status(f"{prefix}Cleared {len(unmount_targets)} stale mount(s) & restarted {len(services_to_restart)} service(s)!" + also)
        else:
            self.set_status(also.strip() or "✅ Nothing to clear.")

    def _delete_remote_and_cascade(self, remote_name: str, cascade: bool) -> None:
        clean_name = remote_name.rstrip(":")
        prefix = _remote_prefix(remote_name)
        # (asked before anything goes: without sudo, root's own script goes on copying to a remote that's only gone here)
        if cascade and any(s.get("trigger") == "cron-root" for _i, s in find_remote_dependents(self.state, remote_name)["syncs"]) and \
                not self._prime_sudo():
            self.set_status(f"Nothing was deleted: a sync that uses {prefix} is run by root, and changing it needs your sudo password.")
            return
        to_edit: list[str] = []   # (jobs whose first destination was on it, but that have others)

        fh_keep(rclone_config_path(), f"before deleting the rclone remote {clean_name}:")
        res = subprocess.run(
            ["rclone", "config", "delete", clean_name],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            err = (res.stderr or res.stdout).strip()
            self.set_status(f"❌ Failed to delete remote {clean_name}: {err}")
            return
        log_activity("Remote", f"rclone remote '{clean_name}' deleted" + (" (with its jobs)" if cascade else ""))

        removed_mounts = 0
        removed_syncs = 0
        removed_restic = 0
        unchanged: list[str] = []   # jobs with other destinations too, whose script couldn't be changed
        root_kept: list[str] = []   # syncs root still runs (its schedule couldn't be taken down): kept, said

        if cascade:
            keep_mounts = []
            for m in self.state.get("mounts", []):
                if _spec_uses_remote(m.get("remote", ""), prefix, "mount"):
                    svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
                    system = m.get("scope") == "system"
                    unit = system_mount_unit(m) if system else ""
                    if system and not unit:      # (names a file that can't be its own: off the list, and no file touched)
                        removed_mounts += 1
                        continue
                    svc = os.path.basename(unit) or svc
                    if system and not self._prime_sudo():
                        keep_mounts.append(m)
                        continue
                    trash_save("mount", m, [unit or m.get("unit_path") or str(SYSTEMD_USER_DIR / svc)],
                               [(svc, m.get("scope") or "user")])
                    if system:       # a system service found on the computer: needs sudo
                        self._sudo_systemctl("disable", "--now", svc)
                        unmount_path_lazy(m["mount_point"])
                        subprocess.run(["sudo", "-n", "rm", "-f", "--", unit],
                                       capture_output=True)
                        self._sudo_systemctl("daemon-reload")
                        removed_mounts += 1
                        continue
                    run_systemctl_user("disable", "--now", svc)
                    unmount_path_lazy(m["mount_point"])
                    for svc_file in {SYSTEMD_USER_DIR / svc, Path(m.get("unit_path") or SYSTEMD_USER_DIR / svc)}:
                        if svc_file.exists():
                            svc_file.unlink()
                    removed_mounts += 1
                else:
                    keep_mounts.append(m)
            if removed_mounts > 0:
                self.state["mounts"] = keep_mounts
                run_systemctl_user("daemon-reload")

            for s in list(self.state.get("syncs", [])):
                dest_parts = sync_dests(s)
                remaining_dests = [d for d in dest_parts if not _spec_uses_remote(d, prefix, "sync")]
                whole = _spec_uses_remote(s.get("source", ""), prefix, "sync") or (dest_parts and not remaining_dests)
                if whole:   # (taken away the one way syncs are: root still running it → stays listed, said)
                    if take_down_sync_job(self.state, s)[0]:
                        removed_syncs += 1
                    else:
                        root_kept.append(s.get("label") or s["id"])
                elif len(remaining_dests) < len(dest_parts):   # (only some destinations used it: the rest stay)
                    old = dict(s)
                    set_sync_dests(s, remaining_dests)
                    ok, why = apply_sync_job(self.state, s, old)
                    if ok:
                        removed_syncs += 1
                    else:      # (its script still names it: listed that way, and said)
                        sync_put_back(self.state, s, old)
                        unchanged.append(f"{s.get('label') or s['id']} ({why})")

            # (a job's destinations one by one: only those on this remote go — a job whose FIRST destination is on it
            # but that has others is kept as it is and named, to be edited: its other destinations stay protected)
            for key in ("restic_jobs", "backup_jobs"):
                keep = []
                for j in self.state.get(key, []):
                    kind = "restic" if key == "restic_jobs" else j.get("engine", "borg")
                    uses = lambda r, k=kind: _spec_uses_remote(r.get("repo", ""), prefix, k)   # noqa: E731
                    main_on = uses(j)
                    extras = [r for r in j.get("extra_repos") or [] if isinstance(r, dict)]
                    extra_on = [r for r in extras if uses(r)]
                    if main_on and len(extra_on) == len(extras):          # every destination on it: the job goes
                        if key == "restic_jobs":
                            remove_restic_job_files(j["name"], j)
                        else:
                            remove_backup_job_files(j["engine"], j["name"], j)
                        removed_restic += 1
                        continue
                    if main_on:
                        to_edit.append(j["name"])
                    elif extra_on:
                        j["extra_repos"] = [r for r in extras if not uses(r)]
                        ok, why = self._regenerate_job(kind, j)
                        if ok or "but timer enable failed" in why:      # (that one: the script itself is written)
                            removed_restic += 1
                        else:
                            j["extra_repos"] = extras
                            unchanged.append(f"{j['name']} ({why})")
                    keep.append(j)
                self.state[key] = keep

            save_state(self.state)

        self.refresh_all()
        if self.log_streaming:
            self.restart_log_stream()

        kept = (f" ⚠️ Still run by root (its schedule couldn't be taken down — remove again): {', '.join(root_kept)}."
                if root_kept else "")
        if unchanged:
            kept += f" ⚠️ Still set to copy to {prefix} too, which fails now: {', '.join(unchanged)} — open and take it out."
        if to_edit:
            kept += (f" ⚠️ Kept, to edit: {', '.join(to_edit)} — their first destination was on {prefix}; "
                     "their other destinations stay as they are.")
        if cascade and (removed_mounts or removed_syncs or removed_restic):
            self.set_status(
                f"✅ Deleted '{clean_name}' + removed {removed_mounts} mount(s), {removed_syncs} sync(s) & {removed_restic} backup job(s)."
                + kept)
        else:
            self.set_status(f"✅ Deleted remote '{clean_name}' from rclone config." + kept)

    def _run_ssh_key_wizard(self, cfg: dict) -> None:
        port = cfg.get("port", "22").strip() or "22"
        gen_new = cfg.get("gen_new", False)
        key_name = cfg.get("key_name", "id_ed25519").strip() or "id_ed25519"
        selected_pub = cfg.get("selected_pub", "")
        targets = parse_ssh_targets(cfg.get("target", ""), os.environ.get("USER", ""), port)

        if not targets or any(not t["user"] for t in targets):
            self.set_status("❌ Enter at least one target as user@host (e.g. user@192.168.1.50).")
            return

        if not shutil.which("ssh-keygen") or not shutil.which("ssh-copy-id"):
            self.require_deps("view-ssh")
            return

        SSH_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        if gen_new or not selected_pub:
            # (a key anywhere on this computer may be named by its full path)
            priv_path = Path(os.path.expanduser(key_name)) if key_name.startswith(("/", "~/")) else SSH_DIR / key_name
            pub_path = Path(f"{priv_path}.pub")
        else:
            pub_path = Path(selected_pub)
            priv_path = pub_path.with_suffix("")

        if gen_new and pub_path.exists():      # (only its .pub: the key itself is on a stick or in an agent)
            self._result("🔑 SSH key", False, f"A key called {priv_path} exists already, and the hosts, syncs and backups that use it would be locked out "
                         "by a new key in its place. Nothing was changed: choose another name for the new key, or use the one you have.")
            return

        results: list[tuple[dict, str]] = []  # (target, "ok" | "copy-failed" | "verify-failed: why")
        with self.suspend():
            many = len(targets) > 1
            print(f"\n=== Guided SSH Key Setup — {len(targets)} host(s) ===\n")
            # (never over a private key that's there: ssh-keygen only asks "Overwrite (y/n)?", and with y the key every other host,
            # sync and backup logs in with is gone. Its public half, when that's missing, is made from it)
            if os.path.lexists(priv_path):
                print(f">>> Using your key {priv_path}\n")
                if not pub_path.exists():
                    print("    Its public half (.pub) is missing and is made from it now (a passphrase is asked for if it has one).\n")
                    made = subprocess.run(["ssh-keygen", "-y", "-f", str(priv_path)], stdout=subprocess.PIPE, text=True)
                    why = "" if made.returncode == 0 and made.stdout.strip() else "ssh-keygen couldn't read the key."
                    if not why:
                        try:
                            with open(pub_path, "x") as fh:
                                fh.write(made.stdout.strip() + "\n")
                        except OSError as e:
                            why = f"{pub_path}: {e.strerror or e}"
                    if why:
                        print(f"\n❌ The public half couldn't be made, so nothing was copied: {why}")
                        press_enter("Press Enter to return to Backup Manager...")
                        self.refresh_all()
                        return
            elif gen_new or not pub_path.exists():
                priv_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                print(f">>> Generating Ed25519 SSH key pair at {priv_path}")
                print("    A passphrase means a stolen copy of the key is useless. Leave it empty only if rclone or\n"
                      "    scheduled backups must use this key on their own (then keep it for backups only).\n")
                gen_res = subprocess.run(
                    ["ssh-keygen", "-t", "ed25519", "-f", str(priv_path), "-C", ssh_key_label()]
                )
                if gen_res.returncode != 0 or not pub_path.exists():
                    print("\n❌ SSH key generation did not complete.")
                    press_enter("Press Enter to return to Backup Manager...")
                    self.refresh_all()
                    return
                fsync_folder(priv_path, pub_path, pub_path.parent)      # (before any host knows it: empty after a power cut, it opens none of them)
            else:
                print(f">>> Using existing public key {pub_path}\n")
            if many:
                print("You'll be asked for each host's password once (and to accept new host keys).\n")

            for i, t in enumerate(targets, start=1):
                target = f"{t['user']}@{t['host']}"
                print(f"\n--- [{i}/{len(targets)}] {target} (port {t['port']}) ---")
                copy_res = subprocess.run(["ssh-copy-id", "-i", str(pub_path), "-p", t["port"], target])
                if copy_res.returncode != 0:
                    print("❌ ssh-copy-id failed (check host, port, user and password).")
                    results.append((t, "copy-failed"))
                    continue
                test_res = subprocess.run(
                    ["ssh", "-i", str(priv_path), "-p", t["port"], "-o", "BatchMode=yes",
                     "-o", "ConnectTimeout=8", target, "echo SSH_KEY_AUTH_OK"],
                    capture_output=True, text=True,
                )
                if test_res.returncode == 0 and "SSH_KEY_AUTH_OK" in test_res.stdout:
                    print("✅ Passwordless SSH authentication verified!")
                    results.append((t, "ok"))
                else:
                    why = (test_res.stderr or "").strip().splitlines()[-1:] or ["unknown error"]
                    if priv_path.is_file() and subprocess.run(["ssh-keygen", "-y", "-P", "", "-f", str(priv_path)], capture_output=True).returncode != 0:
                        why = [f"the key has a passphrase and no ssh-agent holds it, so nothing here can use it yet. Run "
                               f"`ssh-add {shlex.quote(str(priv_path))}` in a terminal, then this setup again with the same key"]
                    print(f"⚠️ Key copied, but the login test failed: {why[0]}")
                    results.append((t, f"verify-failed: {why[0]}"))

            if many:
                print("\n=== Summary ===")
                for t, res in results:
                    mark = "✅" if res == "ok" else "❌"
                    print(f"  {mark} {format_ssh_target(t):40} {res if res != 'ok' else 'ready'}")
            press_enter()

        verified = [t for t, res in results if res == "ok"]
        for t in verified:
            self._record_ssh_host(t["user"], t["host"], t["port"], str(priv_path))
        self.refresh_all()
        self.refresh_ssh_page()
        failed = len(results) - len(verified)
        if not verified:
            self.set_status(f"⚠️ SSH key setup didn't succeed for {len(results)} host(s).")
            return
        self.set_status(f"✅ SSH key verified on {len(verified)} host(s)"
                        + (f", {failed} failed" if failed else "") + f" (key: {priv_path}).")
        if len(verified) == 1:
            t = verified[0]
            self._offer_rclone_remote(t["user"], t["host"], t["port"], str(priv_path))
        else:
            self._offer_rclone_remotes_batch(verified, str(priv_path))

