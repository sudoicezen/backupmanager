# backupmanager — notes for Claude

A Textual (Python) TUI that guides people through backups, syncs, snapshots and recovery on Linux. It
generates plain scripts, systemd units and cron lines — the user must never depend on backupmanager itself
to run or restore their backups.

## Layout and build — read this first

- `backupmanager.py` is shipped as ONE file on purpose (one-file install, the self-updater swaps that one
  file, copy it to a rescue machine and run it). ~53k lines.
- The same code lives in `src/` as ~85 slices listed in order in `src/PARTS`:
  `src/lib/` (features, modals, help texts, demo, lab), `src/app/` (methods of `BackupManagerApp`, one file
  per page — they start indented), `src/main.py` (flags, start-up). They share one namespace: no imports
  between them.
- `python3 tools/build.py` → rebuild `backupmanager.py` from `src/`.
  `python3 tools/build.py --split` → update `src/` after editing the big file.
  `python3 tools/build.py --check` → CI fails if they differ. **Always commit both.**
- A new piece: add the file under `src/lib` or `src/app` and a line in `src/PARTS` (file, TAB, its first
  line with letters in it). App pieces go before `main.py`, after the last `src/app/` piece.
- `modules/docker.py`, `modules/podman.py`, `modules/container_common.py` are downloadable modules; each is
  pinned by SHA-256 in `MODULE_INDEX` — change a module → update its hash.

## Tests and CI

- `cd tests && python -m pytest -q -p no:cacheprovider --timeout=180` (needs `textual pytest pytest-asyncio
  pytest-timeout`). `test_page_and_its_buttons` opens every page and presses every button.
- GitHub Actions: `screens` job (build check + all tests), then `screenshots` (main only): runs
  `backupmanager.py --screenshots` (demo mode) and force-pushes the SVGs to the `screenshots` branch, which the
  README embeds.
- Before pushing, grep the tests for anything you changed (e.g. `LAB_PACKAGES`) — several tests assert on
  specific contents.

## Release routine (every change)

1. Bump `APP_VERSION` in `src/lib/00_header_bootstrap.py` — format `YYYY.MM.DD.N`, N keeps counting up.
2. Add a changelog entry at the top of the README's changelog (`### YYYY.MM.DD.N`), plain language.
3. `python3 tools/build.py`, run the tests, commit, push, check CI went green.
4. Keep the practice lab (exercises, `@@MENU:view-…@@` tokens) and demo mode in step with menu/feature changes.

## Rules the owner set (keep them)

- **No personal information** anywhere in code, tests, docs or commits: no real names, usernames, home paths,
  hostnames or domains. Use generic ones (the demo uses user `alex`, host `homeserver`).
- **Never embed secrets** (repository passwords, webhook URLs, tokens) in files.
- **Firewall:** never change the user's firewall rules without a clear warning and an opt-out.
- **Destructive actions:** warn, explain, and ask for typed "I agree" (`_confirm(..., variant="error")` →
  AgreeModal). Don't block — "too child safe" is a complaint: warn and allow an override.
- **SSH:** advanced features need key login; only the first key setup may use a password.
- **Guide, don't own:** generate plain scripts/units/cron lines the user can read and run without the app.
- User-facing text: plain words, short, beginner-friendly; explain the idea before the command.

## UI patterns (Textual)

- Forms: `FormModal(title, fields, ok_label, variant, validate)`; fields are dicts (`input`, `select`,
  `checkbox`, `note`, `text`). Menus: `self._menu_fns(title, [(label, fn), …])`, `ActionMenuModal`.
- Messages: `self._result(title, ok, text)`, `self._show_text(title, text)`, `self.set_status(text)`.
- Background work: `@work(thread=True, exclusive=True, group=…)` + `self.call_from_thread(...)`.
- Root commands the user should see: `self._run_terminal_steps([argv, …], intro)`.
- Pages: a `Vertical(id="view-x", classes="view-pane")` in `src/app/00_app_core.py` compose; menu entry in
  `CATEGORY_UTILITIES`; help in `VIEW_HELP` (`src/lib/25_help_texts.py`); table columns in
  `src/app/04_snapshots_engines.py`; Enter-on-row menus via `self.module_row_menus["table-id"]`; refresh hook in
  the view-switch handler (`src/app/20_plugins_repo_maintenance.py`); button dispatch chain in
  `src/app/32_copy_hardening_rest.py` (`_handle_x_button(bid) -> bool`).
- Pages with ≥3 buttons get a `≡ Actions` menu (`_compact_toolbars`). Buttons whose label matches
  `ROW_PICK_RE` (words like "start", "remove", "details") first ask "which row?" when chosen from that menu —
  add whole-page buttons to `ROW_PICK_SKIP`. Pin important buttons with `COMPACT_PINNED`.
- Plugins: `PLUGINS` in `src/lib/02_catalog_plugins_dependencies.py` (each has `group` + `goal` for the 🚀
  Guided Setup, `tools` for auto-detection). New areas → new plugin; core pages stay always on.

## Big features (where to look)

- Practice lab (throw-away libvirt VMs): `src/lib/44_practice_lab.py` (cloud-init, packages, apt cache on
  lab-cloud), `45_vm_storage.py` (dir / ZFS zvol / Btrfs storage, `lab-up.sh`), `47_rehearsal_gateway.py`
  (exercises `LAB_EXERCISES`, faults, README-LAB). Lab password `backuplab123`. The disk location is asked every
  time. `src/app/14_practice_lab.py` is the page.
- Recovery rehearsal (rebuild in a sandbox VM): `46_rehearsal.py`, `47_rehearsal_gateway.py`, `app/18_…`.
- Virtual machines page: `src/lib/49_virtual_machines.py`, `src/app/33_virtual_machines.py`.
- Demo mode (`--demo`, `--screenshots [dir]`): `src/lib/33_demo.py` — fakes commands via `demo_answer`; add
  fake answers when a new page runs new commands, and a `SCREENSHOTS` entry for new pages.
- Debug report (redacted): `src/lib/42_debug.py`.

## Ideas not done yet

- True download-on-demand modules (practice lab + rehearsal first, Docker-module pattern).
- Share the lab engine with the sister project `learn-linux-101` later (it started as a copy).
- The lab's package cache and lighter package list (2026.12.07.55) haven't been through a real full build yet.
