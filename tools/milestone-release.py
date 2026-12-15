#!/usr/bin/env python3
"""Publish a GitHub Release for a milestone (the owner, 2026-12-14: every build is tagged; a release page only when
the owner says so). Its notes are every CHANGELOG.md entry since the last GitHub Release, newest first; the one-file
backupmanager.py is attached.

    python3 tools/milestone-release.py 2026.12.10.252 [--dry-run] [--since=VERSION]

Needs the gh CLI, logged in. The tag vVERSION must already be pushed (the normal release routine does that)."""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIRST_SINCE = "2026.12.10.240"   # (the first release covers the trim and after: .241 on — the rest is in CHANGELOG.md)


def entries() -> list[tuple[str, str]]:
    """(version, text) of every changelog entry, newest first."""
    text = (ROOT / "CHANGELOG.md").read_text()
    parts = re.split(r"^### (\d{4}\.\d{2}\.\d{2}\.\d+)\s*$", text, flags=re.M)
    return [(parts[i], parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2)]


def last_release() -> str:
    """The newest FULL release (a milestone) — pre-releases don't count."""
    out = subprocess.run(["gh", "release", "list", "--limit", "100", "--json", "tagName,isPrerelease"],
                         capture_output=True, text=True, cwd=ROOT)
    rows = json.loads(out.stdout or "[]") if out.returncode == 0 else []
    full = [r for r in rows if not r.get("isPrerelease")]
    return full[0]["tagName"].lstrip("v") if full else ""


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    version, dry = args[0], "--dry-run" in sys.argv
    tag = f"v{version}"
    if subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"], cwd=ROOT,
                      capture_output=True).returncode != 0:
        print(f"No tag {tag} — release the version first (tag + push), then make it a milestone.")
        return 1
    opt = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--since=")), "")
    since = opt or last_release() or FIRST_SINCE
    picked, started = [], False
    for v, body in entries():
        if v == version:
            started = True
        if started:
            if v == since:
                break
            picked.append((v, body))
    if not picked:
        print(f"{version} isn't in CHANGELOG.md.")
        return 1
    first = not last_release()
    head = (f"The first GitHub Release — what changed in the last {len(picked)} versions. Every version has a tag; "
            "the full history is in CHANGELOG.md.\n\n" if first else
            f"Everything since the last release ({since}): {len(picked)} version(s).\n\n")
    notes = head + "\n\n".join(f"### {v}\n\n{b}" for v, b in picked) + \
        "\n\n---\nUpdate from inside the app (⬆ Check for Updates) or download `backupmanager.py` below."
    title = f"backupmanager {version}"
    if dry:
        print(title)
        print(notes)
        return 0
    notes_file = ROOT / ".milestone-notes.md"
    notes_file.write_text(notes)
    # (the script exactly as it was at that tag — never the working copy, which may already be a later version)
    asset_dir = ROOT / ".milestone-asset"
    asset_dir.mkdir(exist_ok=True)
    asset = asset_dir / "backupmanager.py"
    shown = subprocess.run(["git", "show", f"{tag}:backupmanager.py"], cwd=ROOT, capture_output=True)
    if shown.returncode != 0:
        notes_file.unlink(missing_ok=True)
        asset_dir.rmdir()
        print(f"Couldn't read backupmanager.py at {tag}.")
        return 1
    asset.write_bytes(shown.stdout)
    exists = subprocess.run(["gh", "release", "view", tag], cwd=ROOT, capture_output=True).returncode == 0
    try:
        if exists:   # (CI made it a pre-release when the tag was pushed: promoted to a full release)
            r = subprocess.run(["gh", "release", "edit", tag, "--prerelease=false", "--latest", "--title", title,
                                "--notes-file", str(notes_file)], cwd=ROOT)
        else:
            r = subprocess.run(["gh", "release", "create", tag, str(asset), "--title", title,
                                "--notes-file", str(notes_file), "--verify-tag", "--latest"], cwd=ROOT)
    finally:
        notes_file.unlink(missing_ok=True)
        asset.unlink(missing_ok=True)
        asset_dir.rmdir()
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
