# Add-ons and their versions

Optional parts of backupmanager (Docker / Podman, the firewall, WireGuard, sharing, the uptime and remote-health
monitors, the disk tools, the recovery rehearsal, the Backrest importer) are **add-ons**: files in `modules/`, off
until you turn them on under 🧩 Plugins. Since 2026.12.10.254 each add-on has **its own version**, so a fix to one
ships as that add-on's new version — not as a new backupmanager.

## How it works for you

- **⬆ Check for Updates** lists app updates and add-on updates separately ("🧩 Docker/Podman 2 → 3"), with what's new.
  **🧩 Update Add-ons** downloads them; they're used from the next start (scheduled jobs pick them up at their next
  run — and jobs never depend on an add-on to run at all).
- **Every add-on file is checked before it's used.** It must be one of:
  1. the version this backupmanager was released with (its fingerprint is built into the script — works offline and
     on a first install), or
  2. a newer version you took from ⬆ Check for Updates — checked against the add-on list in the repository
     (`modules/index.json`), and, when you trust a signing key (🔏 Signed Updates), against the signed checksums, or
  3. in a git checkout: a version listed in the checkout's own `modules/index.json` (trusted like the script itself).
- **An add-on that needs a newer backupmanager isn't offered** — it comes with that app update.
- **Updating backupmanager itself** brings every add-on you have to the version that release was made with (or
  newer).

## For whoever changes an add-on

1. Change it (built add-ons: their pieces in `src/`, listed under `@module` in `src/PARTS`).
2. In `modules/versions.json`: raise its `version`, set `notes` (one line: what's new), and `core_min` if it now
   needs a newer backupmanager. `tools/build.py` refuses to build until the version is raised.
3. `python3 tools/build.py` writes `modules/index.json` — the app file doesn't change.
4. Add a line to the add-on's section of `modules/CHANGES.md`, run the tests, commit and push. No app version, no tag,
   no GitHub release.

When `APP_VERSION` is raised (an app release), the build pins every add-on as it is then: those become that version's
built-in baseline.

## Releases on GitHub

Every app version gets a git **tag** only (listed under the repository's Tags, with its source); milestones are made
full releases with `tools/milestone-release.py` (the repo's "Latest release" is always a milestone). Only releases
notify people who watch the repository; tags don't, so a new version stays quiet until a milestone. The in-app
updater reads the repository itself, not GitHub Releases.
