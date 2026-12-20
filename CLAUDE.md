# backupmanager — notes for Claude

A Textual (Python) TUI that guides people through backups, syncs, snapshots and recovery on Linux. It
generates plain scripts, systemd units and cron lines — the user must never depend on backupmanager itself
to run or restore their backups.

## Layout and build — read this first

- `backupmanager.py` is shipped as ONE file on purpose (one-file install, the self-updater swaps that one
  file, copy it to a rescue machine and run it). ~66k lines (+ the built modules).
- The same code lives in `src/` as ~85 slices listed in order in `src/PARTS`:
  `src/lib/` (features, modals, help texts, demo, lab), `src/app/` (methods of `BackupManagerApp`, one file
  per page — they start indented), `src/main.py` (flags, start-up). They share one namespace: no imports
  between them.
- `python3 tools/build.py` → rebuild `backupmanager.py` (and built modules + their fingerprints) from `src/`.
  `python3 tools/build.py --split` → update `src/` after editing the big file or a built module.
  `python3 tools/build.py --check` → CI fails if they differ. **Always commit src/, backupmanager.py and modules/.**
- **Built modules:** pieces after `@module <name> …` in `src/PARTS` go into `modules/<name>.py`. Today: `vmlab`
  (lib 44–47 rehearsal pieces: cloud images, VM storage, rehearsal, gateway + app/18_rehearsal) `wireguard` (lib/07 + app/23_wireguard; the page
  layout is in app/22) and `firewall` (lib/11b + app/22b; the
  shared helpers — settings file, systemctl, clipboard — stay core in lib/11) and `backrestimport` (lib/10b + app/08b: the Backrest importer; imported plans run without it) and `disktools` (lib/06b + app/24b: partition tables, add/delete partition, guided partitioning, Wipe, NUKE — buttons in `DISKTOOLS_BUTTONS` offer it; Format, cfdisk, bootable USB, new pools stay core for offline recovery) and `remotehealth` (lib/08b + app/23b: the live SSH health dashboard, plugin `health`; the fleet look and `_health_all_hosts` stay core) and `uptime` (lib/32b + app/17b: the checks, their every-minute timer and the status web server; what's read — monitor_rows, everything_report, status_data, anomaly alerts — stays core in lib/32; `--watch` without it → `watch_module_missing`, never a download) and `sharing` (lib/11c + app/26b: Samba shares / NFS exports from
  this computer; mounting other computers' shares (fstab page) and Syncthing stay core). They're "namespace" modules: exec'd in the main
  script's globals after the SHA-256 check (`load_namespace_module`), their app/ methods copied onto
  BackupManagerApp. Page *layouts* stay in core (`src/app/00_app_core.py`; WireGuard's and the firewall's in
  `src/app/22_ssh_firewall.py`), with `ns-needs` / `ns-install` classes and `_ns_page_ready`; core code calling into a module must check `"vmlab" in NS_LOADED` (or `self._ns_offer`).
  Core keeps what other pages need: `47_lab_core.py` (`menu_path`, and `lab_leftovers` for the retired lab's Doctor row),
  `dr_host_stacks` (in 10_backrest). Tests load the module in `conftest.py`.
- A new piece: add the file under `src/lib` or `src/app` and a line in `src/PARTS` (file, TAB, its first
  line with letters in it). App pieces go before `main.py`, after the last `src/app/` piece; a piece for a
  built module goes in its `@module` section (lib/ pieces first, then app/).
- `modules/docker.py`, `modules/podman.py`, `modules/container_common.py` are hand-written downloadable modules;
  each is pinned by SHA-256 in `MODULE_INDEX` — `tools/build.py` updates those hashes for you.

## Linux tools reference (owner, 2026-12-12)

- `docs/LINUX_TOOLS.md`: the standard Linux command-line tools that matter for the generated scripts (coreutils,
  util-linux, findutils, systemd tools, archive/compression, bash itself…): how each helps, how it can hurt, per-distro
  availability, safe flags, the top traps. **Before building something, check whether a tool already does it** (e.g.
  `diff -u` for the Conflicts view) and read its traps there; claims marked [m] are unverified — check before relying.

- `docs/TOOL_CONTRACTS.md` (owner's idea, 2026-12-20): what the scripts rely on in rclone, restic, Borg, Kopia and rsync, each
  line with a real test in `tests/test_tool_contracts.py`. Look there before using a program's output; a new habit found → the line
  and its test first, then the fix.

## Tests and CI

- **Test environment:** the system python has no pytest. Use the project's git-ignored venv `.venv-tests/`
  (make it if missing: `python3 -m venv .venv-tests && .venv-tests/bin/pip install -r tests/requirements.txt`).
  Run: `cd tests && ../.venv-tests/bin/python -m pytest -q -p no:cacheprovider --timeout=600 -n 4` (~2 min with
  pytest-xdist; each worker gets its own throw-away HOME from conftest.py, so tests must never share fixed paths).
- **Versions are pinned** in `tests/requirements.txt` (Textual 8.2.8 today); CI installs the same file. Write
  code for that Textual version — check its API in `.venv-tests` rather than guessing. Users get the newest
  Textual (`_bootstrap_textual`), so after a Textual release bump the pin, run the tests and fix what changed.
- Check UI changes yourself with headless tests (`async with app.run_test() as pilot:`, see `close_popups` in
  `tests/test_screens.py`) instead of assuming a screen renders. `test_page_and_its_buttons` opens every page
  and presses every button.
- Generated systemd units are checked by `systemd-analyze verify`: user units in
  `test_generated_systemd_units_pass_systemd_analyze`, root units (Backrest plans + checks + drills,
  replication, snapshot schedules, disk health) in `test_root_systemd_units_pass_systemd_analyze` — that one
  catches `_sudo_install_file` and blocks sudo/systemctl, so nothing is installed or started. A new kind of
  unit → add it to one of them; build unit text in `src/lib/` (not inline in a page) so a test can reach it.
- Tests never touch the real system: `conftest.py` points HOME at a temp folder and blocks
  sudo/ssh/rclone/disk tools.
- GitHub Actions: `screens` job (build check + all tests), then `screenshots` (main only): runs
  `backupmanager.py --screenshots` (demo mode) and force-pushes the SVGs to the `screenshots` branch, which the
  README embeds.
- `tests/test_lint.py` (pyflakes, errors only: undefined names, a variable read before it's set, bad format args)
  reads everything that ships; built add-ons are checked joined to the main script. pyflakes is pinned in
  `tests/requirements.txt`.
- `tests/test_code_rules.py` runs Ruff's bug-finding rules (not style; pinned `ruff` in tests/requirements.txt) over
  everything that ships; ShellCheck also fails on its bug-level warnings (`risky` list). Generated bash: no `set -e`
  (decided 2026-12-15, docs/DECISIONS.md) — check each exit code by hand; `pipefail` where a pipe's failure matters;
  `mktemp` + `trap … EXIT` for temp files; quote every expansion unless it's a flag list meant to split.
  The core and the built add-ons share ONE namespace: every name is defined once (`test_no_name_is_defined_twice`);
  app methods stay under 300 lines (`test_app_methods_stay_readable`; buttons go in a page's `_handle_x_button`). An
  error kept quiet on purpose that could hide a missing check, alert or copy calls `debug_swallowed("where")` in its
  except block (written to the debug log in 🐞 debug mode).
- `tests/test_shellcheck.py` runs ShellCheck (errors only; pinned as `shellcheck-py` in `tests/requirements.txt`) on
  every script the jobs write (as `tools/job-fingerprint.py` renders them, plus rest-server's setup and syncs to another
  computer) and on `tools/*.sh`. Bash built inside Python strings is where quoting bugs hide — keep one list of
  anything both a run and its checks use (e.g. a sync's `SYNC_EXCL`), never two copies.
- `tests/test_downloads_checked.py`: every curl / wget that saves a file or feeds a shell is followed by a checksum or
  signature check, or carries a `download-ok:` note saying why it needn't; never a download piped into a shell.
- Before pushing, grep the tests for anything you changed (e.g. `LAB_PACKAGES`) — several tests assert on
  specific contents.

## Release routine (every change)

1. Bump `APP_VERSION` in `src/lib/00_header_bootstrap.py` — `YYYY.MM.DD.N`: the **real release date** (two-digit month
   and day) + that day's count from 1 (decided 2026-12-15; until then the date stayed `2026.12.10` and N kept counting
   to .254). Never semantic versions or a dropped `.N`/padding: installed copies compare the numbers left to right
   and show update notes only for four-part headings — `1.0.0`, `2026.12.15` or `2026.12.9.1` would strand them.
   `test_version_is_the_release_date` checks it.
2. Update `TESTING.md` (its "Last updated for version" line — a test checks it; the campaign table when a finding
   is fixed; the counts when they change).
3. Add a changelog entry at the top of `CHANGELOG.md` (`### YYYY.MM.DD.N`), plain language; for a tough call,
   say why. `tools/build.py` copies the newest 5 into the README (older installs read their update notes
   there); `--check` fails if they differ.
   **Batch app versions** (the owner, 2026-12-14): a finished feature or a day's fixes per version, not one per fix —
   versions are git tags only (no GitHub pre-releases since 2026-12-15: those notified every watcher).
   **An add-on-only change is not an app release:** raise its `version` (+ `notes`) in `modules/versions.json`, a line
   in `modules/CHANGES.md`, build (writes `modules/index.json`; the app file stays the same), test, commit, push — no
   APP_VERSION, no tag. See docs/ADDONS.md.
4. `python3 tools/build.py`, run the tests, commit, then tag the release commit
   (`git tag -a vYYYY.MM.DD.N -m "Release YYYY.MM.DD.N"`) and push both (`git push && git push origin vYYYY.MM.DD.N`);
   check CI went green. Every release since the first has a `v…` tag (backfilled 2026-12-10; a version number used
   twice got the newer commit). **GitHub Releases only for milestones the owner names** (decided 2026-12-14):
   `python3 tools/milestone-release.py VERSION` (notes = changelog entries since the last release; `--dry-run`).
   **Check the test result before committing** — never chain the commit after a test run without reading it.
   **Before every push of main: `tools/before-push.sh`** (refuses when GitHub's last run was red and unexplained, its time limits
   are shorter than the local ones, or something isn't committed or built). After the push, wait for GitHub's run and say how it went.
5. Keep demo mode (and any `@@MENU:view-…@@` tokens) in step with menu/feature changes.

## Design decisions record

- `docs/DECISIONS.md`: why non-obvious choices were made and what they mean for existing users (newest first). Add an
  entry for EVERY decision (the owner's and yours, tough calls included) in the same commit as the change; mark
  "planned" until it ships, and keep it in step when it does.

## Settings format and the bridge (decided 2026-12-10)

- `state.json` carries `settings_format` (`SETTINGS_FORMAT` in `src/lib/01_paths_state.py`). 2026.12.10.130 is the
  **bridge-1** release (git tag `bridge-1`, never delete it): the last one that patched older job scripts in place
  (add_*_to_scripts, upgrade_unlock_limits, regenerate_br_scripts_for_levels). 2026.12.10.132 removed them.
- Settings below the current format (with jobs) are asked once to have their job files written again by this version
  (`_settings_format_check` → `rewrite_all_job_files`); stamped only when that went through cleanly (every failed
  file is a "⚠️" note; no sudo for root jobs = not stamped). The Doctor shows a ⚠️ "rewrite-all" row until then.
  Also checked after a config-backup restore. A new setup / one without jobs is at the current format.
- Kept on purpose (they convert settings or old layouts, and run on every load / start): `migrate_alert_channels`,
  `normalize_sync_jobs`, `autostart_refresh` (keeps the autostart block current — not an old-version patch), `migrate_legacy_sync_setup` + `fix_mount_unit_names` (the old single sync service: rewriting
  alone would leave it running next to the per-job ones — double syncs), the plugin migration, `_migrate_hardening_opts`.
- A future change that needs old files put right → raise `SETTINGS_FORMAT`; the same check rewrites the job files.
- `tests/test_job_fingerprint.py` enforces it: `tools/job-fingerprint.py` renders the job files for a fixed sample
  setup; when they change and the format didn't, the test fails. Raise the format (or say in the changelog why existing
  jobs don't need it), then `python3 tools/job-fingerprint.py --write`.
- `tests/test_real_runs.py` runs each engine's generated script for real (backup, restore, compare); CI's `real-tools`
  job also runs `tools/root-checks.sh` (throw-away ZFS pools / Btrfs from files) on every push.

## Rules the owner set (keep them)

- **Core logic: the user's security and data come first — above features, convenience and speed.** When a
  choice trades safety of their data or secrets against anything else, safety wins: a feature that can lose data
  or leak a secret is fixed or held back before anything new is added. This doesn't mean blocking people: they
  keep control through clear warnings, a safe default and a typed confirmation (see Destructive actions below).
- **No personal information** anywhere in code, tests, docs or commits: no real names, usernames, home paths,
  hostnames or domains. Use generic ones (the demo uses user `alex`, host `homeserver`).
- **Never embed secrets** (repository passwords, webhook URLs, tokens) in files.
- **Firewall:** never change the user's firewall rules without a clear warning and an opt-out.
- **Destructive actions:** warn, explain, and ask for typed "I agree" (`_confirm(..., variant="error")` →
  AgreeModal). Don't block — "too child safe" is a complaint: warn and allow an override.
- **SSH:** advanced features need key login; only the first key setup may use a password.
- **Guide, don't own:** generate plain scripts/units/cron lines the user can read and run without the app.
- User-facing text: plain words, short, beginner-friendly; explain the idea before the command.

## Fixing and reviewing (written by Claude, agreed by the owner 2026-12-16 — open to review)

Claude proposed these rules; they aren't the owner's own like the list above. Follow them, and say so when one doesn't earn
its place. Where each came from, and when to look at them again: `docs/DECISIONS.md`, "How fixes are made and when a
review is done".

**Start with `docs/MISTAKES.md`:** one page of the mistakes made again and again here, and what to do instead. Keep it up to date.

Two full reviews showed where errors came from: of 252 findings, 90 were something already fixed, in another place or not
completely, and 26 were made by an earlier patch.

1. **Fix the mistake everywhere, not the spot.** Before a patch, search for every place with the same cause (the other
   engines, Backrest plans native and imported, the add-ons, the restore script). Fix it in the shared code, with one
   test that goes over all of them.
2. **Look back before patching.** `git log` / `git blame` the faulty lines and search `docs/REVIEW-*.md` and
   `docs/DECISIONS.md`: was this fixed before, did a patch cause it? If a patch did, undoing it is the first candidate.
   The fourth change of the same behaviour goes to the owner: both outcomes and a recommendation.
3. **A fix counts only when somebody other than its author has RUN it:** the ordinary run, a job saved by an older version,
   a second destination, a run cut off halfway.
4. **The reason goes in with the fix:** its `docs/DECISIONS.md` entry is in the same commit.
5. **Tests and reviews never reach the real computer:** no popups, browser, sudo or session services (`tests/conftest.py`
   puts stand-ins first in PATH; scripts outside pytest load it too). Work happens only in its own clone or worktree:
   `cd … || exit 1`.
6. **Small batches:** critical and high first, then the whole suite, then the rest.
7. **Turn a rule into a test where a test can check it,** and keep one test per rule: look for an existing one to extend
   first, and fold duplicates together. A failure names the rule, the file and every place. The text here then only says why.

8. **List who uses it before changing it** (2026-12-20): a new file, setting or id touches the script, the Doctor, the job-files view, the
   restore script and the config backup. `grep` each, and say in the commit which were looked at.
9. **Healthy must look healthy.** Every check that can say ❌ or ⚠️ has a test on a healthy setup where it says nothing.
10. **A window's test goes the whole way:** press its own buttons, fill it in, press OK. Opening and closing it proves little.
11. **A test that failed once is a finding** until its cause is known and written down, also when it passes the next time.
12. **Only a result that was read counts:** its own last line with the number passed, for this commit. A run that was cut off is no result.
13. **Break it on purpose:** `tools/sabotage.py` on the changed lines of anything that deletes, restores, alerts or judges a job. For each break
    nobody noticed: a test, or a word why it doesn't matter.
14. **Another order:** `tools/shuffle-tests.sh` (and `--alone`) before a release.
15. **A new check proves itself on a known fault:** put one back, the check has to find it. Before a release `tools/walk.py` presses everything in
    the demo (about an hour); `tools/before-push.sh` asks for its log, sabotage's and shuffle's, for the very app file that's pushed.

**The finish line:** release when a check of only the new changes finds nothing critical or high and all four test setups
pass. A full line-by-line review only before big releases. Numbers given to the owner are counted, not estimated.

## The core and the feature budget (decided 2026-12-10 — keep it)

- **The core** is what this app is for: **backups, restores, syncs, snapshots and alerts** — plus what protects
  them: sealed root jobs, the 📮 outbox and `bm-alert.py`, the restore kit and config backup, disk health, restore
  drills, the recovery scorecard and ransomware check, remote logins (SSH keys) and the disks page's read-only views.
- **Everything else is an optional module, off by default** (built modules, turned on under 🧩 Plugins): firewall,
  WireGuard, sharing folders from this computer (Samba/NFS), Docker/Podman and the rehearsal.
- **Stayed core after weighing it (2026.12.10.119):** the Virtual machines page (it's VM *backup & restore*, and the
  recovery scorecard warns about unprotected VMs with its code), Syncthing (a way of syncing, small, used by the lab),
  mounting other computers' shares (a common backup destination) and what a recovery needs from the disk tools
  (Format, the cfdisk editor, the bootable USB: made *during* a recovery, maybe offline). Partitioning, Wipe and NUKE
  became the `disktools` add-on in .245 (the owner chose that split).
- **Feature budget:** a new feature must make backing up or restoring safer or easier, or replace something that
  exists. Anything else — and "Advanced" options — is added only when the owner asks for it. Before adding, ask:
  does it serve the core? what does it cost to keep safe? could an existing page do it?
- Safety work comes before new work (see Core logic above). A smaller core is cheaper to keep safe.

## The trim (decided 2026-12-11 — the owner ticked each line; supersedes the lists above where they differ)

- **Feature freeze:** nothing new outside the core unless the owner asks for it.
- **Home shows three things** (done in .246): ♻️ Get a File Back, 🚀 Set Up a Backup, 🛟 Am I Protected? (→ view-recovery), with
  backup health + syncs under them; everything else one level deeper.
- **Become add-ons** (off and out of the menu until turned on; anyone already using one keeps it on, with a one-time
  note): Docker/Podman, firewall, WireGuard, sharing (Samba/NFS), the Remote Health monitor, the uptime monitor (its
  timer works from the local add-on file — never a download at run time), partitioning + secure wipe (the read-only
  disk views and the rescue USB stay core), the recovery rehearsal.
- **Immich** stays an official add-on; its deploy is frozen (kept, not extended).
- **The Backrest importer becomes an add-on** (owner, 2026-12-12) — reading config.json, finding Backrest's container,
  mapping its paths, the "migrate plans" screens. **Imported plans stay core** (br_script, editing, merge/split,
  drills, Doctor rows, the "Backrest still runs these" check): the owner's main system runs plans imported by an early
  release (~.03.30) — they must never depend on the add-on, and every change must keep that old saved shape working.
  Order: fix the import findings first, then move the importer. **Done in 2026.12.10.232:** the `backrestimport`
  built module (lib/10b_backrest_import.py + app/08b_backrest_import.py); `map_to_host`, `parse_mappings`,
  `read_root_file`, `cron_to_oncalendar`, `oncalendar_ok`, `backrest_running` stay core (plans and syncs use them).
  Next: "Convert to a standard backup job" goes INTO this add-on (the owner: that was the importer's whole point —
  as if the plan had always been here, no re-upload).
- **Retired:** Back Up Someone Else Here (.189 — a security risk; only revoking guests left from .176–.188 remains),
  the practice lab (done in 2026.12.10.242: a Doctor row removes its exact VMs/network, typed; its folder only listed) and the AI assistant (done in 2026.12.10.241: `retire_ai_assistant` removes its key file once). Retiring something never leaves access or
  running pieces behind: what it set up on the computer is undone, or listed with how to remove it by hand.
- The plan and its reasons: the owner's Claude Doc "Backupmanager: what stays core, what becomes an add-on, what goes".

## Root and secrets (the owner chose this design — keep it)

- **Root jobs are sealed.** Anything root runs on a schedule (Backrest plans + checks + drills, root-cron syncs,
  replication, snapshot schedules, disk health) never runs, reads or writes anything under your home folder at run
  time — not even by switching to your user. Everything it needs is copied into root-owned places when the job is
  saved (`br_ensure_root_files`, `install_root_rclone_config`, `install_rep_root_files`, root marker records).
- **Alerts from root go through the 📮 outbox** (`src/lib/28_outbox.py`): `bm_outbox` writes a note into
  `/var/lib/backupmanager/outbox/<uid>/` (root-owned, your group may read); a system service with `User=<you>`
  (started by a path unit) runs `--deliver-outbox` and sends it on, honouring the job's alert setting.
- Root writing into a folder that isn't root's (dump folders) does it as that folder's owner (`bm_in`/`bm_put`);
  root deleting snapshots works only inside a root-owned folder it `cd -P`'d into (`ROOT_DIR_GUARD_BASH`).
- **Secrets never on a command line** (`ps`, sudo's log) or in the activity log: use `restic_env_run`,
  `RESTIC_REPOSITORY_FILE`, env vars / stdin. Never copied into file history (`fh_secret_path`).
- Tests enforce this: `test_root_never_runs_or_reads_your_files` (no home path in any root script/unit) and the
  autouse `SECRET_MARK` guard in `tests/conftest.py` (no marked secret in any command a test starts).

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
- **Pages are built on first open** (`LazyPane` in `src/lib/24_modals.py`; every `view-pane` is one). Until then
  its widgets exist but aren't mounted: `self.query_one("#id")` still returns them (the app's override looks them
  up in `_lazy_index`) and anything set on them shows later — but `pane.query(...)`/`self.query(...)` don't see
  them, and `Select.set_options` needs a mounted widget: wrap such calls in `self._when_mounted(widget, fn)`.
  `_switch_to_view` builds the page. Use `self.query_one`, not `self.screen_stack[0].query_one`. `BM_EAGER=1`
  builds everything at start-up (old behaviour). Pages modules mount into are `LazyPane(..., eager=True)`.
- Pages with ≥3 buttons get a `≡ Actions` menu (`_compact_pane`, also run on a lazy page's unmounted widgets). Buttons whose label matches
  `ROW_PICK_RE` (words like "start", "remove", "details") first ask "which row?" when chosen from that menu —
  add whole-page buttons to `ROW_PICK_SKIP`. Pin important buttons with `COMPACT_PINNED`.
- Plugins: `PLUGINS` in `src/lib/02_catalog_plugins_dependencies.py` (each has `group` + `goal` for the 🚀
  Guided Setup, `tools` for auto-detection). New areas → new plugin; core pages stay always on.

## Your own plugins (decided 2026-12-11)

- Anyone may load their OWN plugins: `~/.config/backupmanager/plugins/*.py`, loaded only after the user approved that
  exact file (SHA-256 in state `local_plugins`; a changed file asks again; a file others could write is refused).
  Code: `src/lib/52_local_plugins.py`, `src/app/38_local_plugins.py`; the contract is in `PLUGINS.md` (keep it in step).
- Official plugins: `modules/plugin_*.py`, pinned in `OFFICIAL_PLUGINS` (tools/build.py keeps the fingerprint right,
  like MODULE_INDEX); installed to `~/.config/backupmanager/official-plugins/` (never the user's plugins folder),
  loaded only as the exact pinned file (`official_plugin_state`: on / ready / off (state `official_off`) / outdated /
  missing; key `official:<id>` in LOCAL_PLUGINS); no approval. `modules/plugin_immich.py` is the reference example.
- A plugin decides what's backed up and what runs first; the user picks the rest in the first-backup guide:
  `app._firstrun_guide(preset={...})`.
- **Immich is an OFFICIAL plugin, maintained with the app (owner, 2026-12-11).** Keep it in step with Immich's own
  docs (docs.immich.app › Administration › Backup and Restore — they change between versions); `tools/immich-check.sh`
  (CI real-tools) proves its dump + restore with Immich's own Postgres image, read from Immich's latest release. Official
  plugins are rows of the 🧩 Plugins table (`official:<id>`) and are offered in 🚀 Guided Setup (`OFFICIAL_PLUGINS`
  carries their group/goal/tools/detect_image).

## Big features (where to look)

- The practice lab was retired (.242); its cloud-image/libvirt code (`44_practice_lab.py`, `45_vm_storage.py`) stays for
  the rehearsal.
- Recovery rehearsal (rebuild in a sandbox VM; also in `vmlab`): `46_rehearsal.py`, `47_rehearsal_gateway.py`,
  `app/18_rehearsal.py`. Debug report + breadcrumbs app code: `app/18_debug_breadcrumbs.py` (core).
- Virtual machines page: `src/lib/49_virtual_machines.py`, `src/app/33_virtual_machines.py`.
- Demo mode (`--demo`, `--screenshots [dir]`): `src/lib/33_demo.py` — fakes commands via `demo_answer`; add
  fake answers when a new page runs new commands, and a `SCREENSHOTS` entry for new pages.
- Debug report (redacted): `src/lib/42_debug.py`.

## Ideas not done yet

- **Road map, agreed by the owner 2026-12-16. Low priority: nothing here is started until the rest is stable** (the review's
  fixes are released and hold). Then pick an order across the whole list first. What was tried is said; what was built since is marked.
  1. **Try a restore for real, every week, without touching the real app:** clone the newest ZFS snapshot (Btrfs: a writable
     snapshot), start a second copy of one container stack from the clone on a network with no way out, check that it
     answers and its database is healthy, then remove the copy. To settle first: the copy must never reach the real
     database, mail or ports; which root commands it takes; what is removed after a run that was cut off; memory and time.
     Belongs with the restore drills and the rehearsal add-on.
  2. **An early alarm when far more changes than usual:** ZFS counts what was written since a snapshot
     (`zfs get written@SNAPSHOT`) without reading a file. Compare with the dataset's own normal days, before the next
     backup. Must not cry wolf over one big download.
  3. **A key per job that can only do that job** (SSH): made and installed by the app for a sync, replication or backup to
     another computer: one folder, no shell, for backups add but not delete. Look first at what exists: `rrsync` (comes with
     rsync), `rclone serve restic --append-only`, `borg serve --append-only`, OpenSSH's `restrict`, and our own per-key limits.
     To settle: mirrors must delete, retention then has to run on the server, and existing jobs keep their key until asked.
  4. **A tripwire key** (SSH): a made-up private key left on this computer; on the server it can only send an alert with the
     address it came from. Its entry must never give a login, and our own scans and backups must not set it off.
  5. **A key that ends by itself** (SSH): `expiry-time` in authorized_keys, for a helper's access. Say when it ended.
  6. **A renamed file or folder isn't uploaded again** (rclone `--track-renames`): tried once, 30 MB between two local folders,
     0 bytes copied. To settle: which clouds can move on their side; crypt has no checksums, so another
     `--track-renames-strategy`, and whether that can take one file for another; how it counts in our own "too many deleted"
     hold and with kept copies; the rclone version it needs; rsync syncs.
  7. **A vault** (S3 Object Lock, `--s3-object-lock-mode` and `--s3-object-lock-retain-until-date`): copies nobody can delete
     before a date, the owner included, and that are paid for until then: a loud warning and typed consent.
  8. **A weekly look at a few random files** (rclone `check --download` on a small list): downloads them from the copy and
     compares. A file edited since the last run isn't a fault.
  Of the three rclone ones, 6 comes first.
  9. **Cut a big file out of all old backups** (`restic rewrite --forget --exclude …`, then prune), with a view of what takes
     the most space. Tried on a small repository (restic 0.16.4): 42 MB became 1.1 MB, the rest stayed. It can't be undone:
     show exactly what goes, typed consent, a check of the repository first. Not for append-only places; every snapshot gets
     a new id, so notes that name one (held, last good) must follow.
  10. **Find backups deleted by mistake** (`restic recover`): works until the next prune. Tried: all snapshots forgotten, the
      file came back. The old name, date and host are lost; the new snapshot must not count as a job's newest good one.
      First thing to do: stop the next clean-up.
  11. **Open a backup as a folder** (`restic mount`, also `borg mount` and `kopia mount`): read-only, needs FUSE. Not tried.
      Unmount it when the app closes, and never let a backup or scan walk into it.
  12. **(Built 2026-12-18.)** **ext4's own error count in the disk health check:** `/sys/fs/ext4/<device>/errors_count` with the first and last error's
      time; readable without root on the owner's computer, wakes no disk. Alert when it goes up, with what to do (a check
      with the disk unmounted). Small: the first candidate of the ext4 ones.
  13. **The 5% ext4 keeps for root, on data disks:** `tune2fs -m 1` (about 160 GB more on a 4 TB disk). Never for the system disk
      or one that Docker or a database lives on without saying what the reserve is for. Tried on an image file only.
  14. **Where ext4's spare superblocks are, in the restore kit:** per disk its block size and spare places, with the repair
      command. Tried on an image: first block wiped, `e2fsck -b 32768 -B 4096` on it, the file inside was back. Repair a
      copy of the disk where there is one.
  15. **(Built 2026-12-18.)** **"Copied" means arrived, also through a cloud mount** (rclone's VFS cache): a run that writes to an rclone mount can be
      done while files are only in the cache here. Clonezilla images already wait for rclone's "Dirty" marks
      (`17_snapshots_engines.py`); from reading, other jobs and unmounting don't. It's about a wrong ✅, so look at it first
      when this list is opened: prove it with a run, then wait or say "done, N GB still uploading".
  16. **Caches that can't fill the disk:** `--vfs-cache-min-free-space` for mounts beside the maximum size; `restic cache
      --cleanup` for repositories that are gone.
  17. **A backup that leaves the memory alone:** a limit (systemd `MemoryHigh`) so a run doesn't push your programs' files out
      of memory. Not tried; ZFS's own cache isn't covered by it; too low a limit makes big repositories slow.
  18. **A restic repository that proves itself where it lies:** in `data/`, a file's name is the SHA-256 of its content, so
      `sha256sum -c` on the NAS (or `rclone hashsum sha256` where the cloud gives that sum) finds a damaged pack without the
      password and without a download. Tried: one changed byte in a 30 MB pack was found both ways. It shows the packs are
      whole, not that none is missing or that files come back: the restore drill stays.
  19. **The cloud login never on this computer:** restic talks over SSH to `rclone serve restic --stdio --append-only` on the NAS
      (`-o rclone.program="ssh …" -o rclone.args=…`), which alone holds the cloud's login. Tried without the SSH part: backup
      and list work, `forget` gets "403 Forbidden". Retention must then run on the NAS. Goes with no. 3.
  20. **The whole backup against the live files, with no disk space:** `restic dump latest PATH | tar -d -f - -C /`. Tried:
      one changed byte was named. Every file is also reported for its time (tar drops the fractions): filter that. Reads and
      downloads everything; compare with a snapshot's files, or what changed since is reported too.
  Added 2026-12-17 (agreed by the owner; low priority too, none tried or built). Of these, 21 to 23 belong together and come
  first, then 24, then 25.
  21. **Recipes instead of code** (add-ons): a small data file per program says where its data is, which database to dump first,
      what to stop and what to leave out. Data only, never a command of its own, so it's far safer to share than a plugin,
      which can do anything the user can. Becomes a `_firstrun_guide` preset. To settle: the format, who checks shared ones,
      paths that differ per setup (read them from the container), an image name that only looks like the program's.
  22. **"Found Nextcloud: back it up right?"** A container with a recipe is recognised by its image (as `detect_image` does for
      Immich) and its backup offered. Asked once, "no" is kept. First ones to look at: Vaultwarden, Nextcloud, Paperless, Home
      Assistant, Jellyfin, Nginx Proxy Manager, Seafile; each from the program's own backup docs, which change.
  23. **A recipe proves itself before it's official:** a test starts the program, puts data in, backs up, wipes, restores and
      finds the data again (`tools/immich-check.sh` does this for Immich's database). Run again for new versions.
  24. **(Built: the scorecard's list of places no job covers, with "don't suggest it again"; stopped containers and "couldn't look" since
      2026-12-20. Left: volumes no container uses.)** **"What has no backup?"** The user's folders, container volumes and databases against all jobs. "Left out on purpose" is an
      answer and is kept. Look first at what the scorecard, the Doctor and `vm_unprotected` already say: one list, not a fourth.
  25. **Plug in the drive, get a backup:** a known USB disk starts its own job, is unmounted after it, and "safe to unplug" is said
      only once everything is on the disk. Only the exact disk (its UUID and our breadcrumb), never just any stick; two disks
      in turn; what happens when it's pulled out halfway.
  26. **Space swapped with a friend:** each keeps an encrypted copy the other can't read. Hosting backups for others was retired as
      a security risk (2026-12-11), so only after no. 3 (a key per job, add-only), and a new decision by the owner.
  27. **The envelope:** one printed page in plain words for the family: where the backups are, how to get the photos back, who
      to ask, where the password is kept. Never the password itself. Grows out of the recovery sheet.
  28. **A test bench for add-ons:** one command checks a plugin for secrets on command lines, crashes, slow menus and the
      contract, before anybody approves it. It can't prove a plugin harmless, and says so.
- More built modules: what's left is either small or tangled — Virtual machines (Doctor uses `vm_rows`/
  `vm_unprotected`). The uptime monitor becomes an add-on (the trim, below the core list): its every-minute
  `--watch` timer runs from the local add-on file, never a download. `10_backrest.py`/`11_firewall.py` hold shared helpers (trash, activity log,
  systemctl, state), so only their feature parts could move.
