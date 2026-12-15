#!/usr/bin/env python3
"""Build backupmanager.py (and the built modules) from the pieces in src/ — or cut them back into pieces.

backupmanager.py is shipped as ONE file on purpose: it installs with a single download, updates
itself by swapping that one file, and can be copied to a rescue machine and run. For reading and
reviewing, the same code is kept in src/ as a few dozen pieces, listed in order in src/PARTS.
Joining the pieces gives back backupmanager.py byte for byte.

Features nobody needs on a rescue machine (the practice lab, the recovery rehearsal) are BUILT MODULES:
the pieces after an `@module <name>` line in src/PARTS go into modules/<name>.py instead, which the app
downloads only when that feature is turned on. The build also writes each built module's SHA-256 into
MODULE_INDEX (in src/ and in backupmanager.py), and keeps the hand-written modules' fingerprints right too.

  python3 tools/build.py            src/ → backupmanager.py + modules/<built>.py (+ fingerprints)
  python3 tools/build.py --check    fail if any of them differ from src/ (CI runs this)
  python3 tools/build.py --split    backupmanager.py + built modules → src/ (after editing those files)

Edit whichever you like; run the matching command before committing so both stay the same.
The pieces are plain slices of the file, not separate Python modules: the ones in src/app/ are
methods of BackupManagerApp, so they start indented. In a built module they sit in a class whose
methods are copied onto BackupManagerApp when the module loads.
"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TARGET = ROOT / "backupmanager.py"
MODULES = ROOT / "modules"
INDEX_PIECE = "lib/23_self_update_modules_autostart.py"     # holds MODULE_INDEX
# pieces whose "file": "x.py", "sha256": "…" pairs are kept right (MODULE_INDEX; the official plugins)
FINGERPRINT_PIECES = (INDEX_PIECE, "lib/52_local_plugins.py")
MAIN = ""                                                    # the main file's section in PARTS

MOD_HEAD = ('"""backupmanager module: {name} — {about}\n\n'
            'BUILT by tools/build.py from the src/ pieces listed under "@module {name}" in src/PARTS: edit those,\n'
            'not this file. It runs inside backupmanager.py\'s own namespace, after its SHA-256 matched the one\n'
            'that version of backupmanager.py expects; its page methods are added to BackupManagerApp."""\n'
            'MODULE_KIND = "namespace"\n\n\n')
MOD_CLASS = "class _ModuleAppMethods:     # (methods of BackupManagerApp — copied onto it when the module loads)\n"
MOD_FOOT = "\n_attach_app_methods(_ModuleAppMethods)\n"


def sections() -> dict[str, list[tuple[str, str]]]:
    """{"" (the main file) or a module name: [(file, anchor)]} — anchor = the piece's first line with words."""
    out: dict[str, list[tuple[str, str]]] = {MAIN: []}
    about: dict[str, str] = {}
    cur = MAIN
    for line in (SRC / "PARTS").read_text(encoding="utf-8").splitlines():
        if line.startswith("@module "):
            cur, _, desc = line[len("@module "):].partition(" ")
            out[cur] = []
            about[cur] = desc.strip(" —-") or cur
        elif line.strip() and not line.startswith("#"):
            name, _, anchor = line.partition("\t")
            out[cur].append((name, anchor))
    sections.about = about
    return out


def anchor_of(lines: list[str]) -> tuple[int, str]:
    for i, l in enumerate(lines):
        if any(c.isalnum() for c in l):
            return i, l.rstrip("\n")
    raise SystemExit("a piece has no text in it")


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def module_text(name: str, pieces: list[tuple[str, str]]) -> str:
    lib = [p for p, _ in pieces if not p.startswith("app/")]
    app = [p for p, _ in pieces if p.startswith("app/")]
    if [p for p, _ in pieces] != lib + app:
        raise SystemExit(f"❌ @module {name}: list its lib/ pieces first, then its app/ pieces")
    return (MOD_HEAD.format(name=name, about=sections.about[name]) + "".join(read(p) for p in lib)
            + (MOD_CLASS + "".join(read(p) for p in app) + MOD_FOOT if app else ""))


def fix_fingerprints(index_src: str, module_texts: dict[str, str]) -> str:
    """MODULE_INDEX with every module file's current SHA-256 (built ones from their new text)."""
    def repl(m: re.Match) -> str:
        file = m.group(1)
        stem = file[:-3]
        if stem in module_texts:
            data = module_texts[stem].encode("utf-8")
        elif (MODULES / file).is_file():
            data = (MODULES / file).read_bytes()
        else:
            return m.group(0)
        return f'"file": "{file}",{m.group(2)}"sha256": "{hashlib.sha256(data).hexdigest()}"'
    return re.sub(r'"file": "([A-Za-z0-9_.-]+\.py)",(\s*)"sha256": "[0-9a-f]{64}"', repl, index_src)


# --- add-ons have their own versions (2026-12-14): MODULE_INDEX's fingerprints are the BASELINE an app version was
# released with — refreshed only when APP_VERSION changes; an add-on changed in between ships as its own new version,
# listed in modules/index.json (generated here from modules/versions.json + the files' fingerprints)
VERSIONS = MODULES / "versions.json"
ADDON_INDEX = MODULES / "index.json"


def app_version() -> str:
    m = re.search(r'^APP_VERSION = "([0-9.]+)"', read("lib/00_header_bootstrap.py"), re.M)
    return m.group(1) if m else ""


def module_shas(module_texts: dict[str, str], index_src: str) -> dict[str, str]:
    """file → its current SHA-256 (built ones from their new text)."""
    out = {}
    for file in re.findall(r'"file": "([A-Za-z0-9_.-]+\.py)"', index_src):
        stem = file[:-3]
        data = module_texts[stem].encode("utf-8") if stem in module_texts else \
            (MODULES / file).read_bytes() if (MODULES / file).is_file() else None
        if data is not None:
            out[file] = hashlib.sha256(data).hexdigest()
    return out


def addon_index(module_texts: dict[str, str], index_src: str) -> tuple[str, str, list[str]]:
    """(the INDEX piece — baseline refreshed only on a new APP_VERSION, modules/index.json's text, problems)."""
    ver = app_version()
    vers = json.loads(VERSIONS.read_text())["modules"] if VERSIONS.is_file() else {}
    # (compared with the LAST COMMITTED list, not the working copy: building twice while working on an unpushed
    # version mustn't make its version climb — the review of .254)
    try:
        committed = subprocess.run(["git", "show", "HEAD:modules/index.json"], cwd=ROOT, capture_output=True,
                                   text=True, timeout=30)
        old = json.loads(committed.stdout) if committed.returncode == 0 and committed.stdout.strip() else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        old = {}
    if not old and ADDON_INDEX.is_file():
        old = json.loads(ADDON_INDEX.read_text())
    shas = module_shas(module_texts, index_src)
    ids = dict(re.findall(r'"([a-z_]+)": \{"title": "[^"]*", "file": "([A-Za-z0-9_.-]+\.py)"', index_src))
    file_id = {f: i for i, f in ids.items()}
    new_core = old.get("core") != ver
    problems = []
    # (each add-on as the LAST RELEASE pinned it — before this build re-pins them: what changed since then is compared
    # with this, never with the last commit (round 6: add-ons changed between releases kept an old core_min, and the
    # release build saw "unchanged since HEAD" — older apps would have taken add-ons that need the new one))
    # (read from the last COMMIT's piece: a second build before the commit — the routine — sees this build's re-pinned
    # piece in src/, and would put core_min back)
    pinned = index_src
    if new_core:
        r = subprocess.run(["git", "show", f"HEAD:src/{INDEX_PIECE}"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode == 0 and r.stdout:
            pinned = r.stdout
    released_sha = dict(re.findall(r'"file": "([A-Za-z0-9_.-]+\.py)",\s*"sha256": "([0-9a-f]{64})"', pinned))
    if new_core:     # (a new app version: it pins every add-on as it is now, and their versions)
        index_src = fix_fingerprints(index_src, module_texts)
        base = {i: int(vers.get(i, {}).get("version", 1)) for i in ids}
        index_src = re.sub(r"MODULE_BASE_VERSIONS: dict\[str, int\] = \{[^}]*\}",
                           "MODULE_BASE_VERSIONS: dict[str, int] = " + json.dumps(base), index_src)
    base_sha = dict(re.findall(r'"file": "([A-Za-z0-9_.-]+\.py)",\s*"sha256": "([0-9a-f]{64})"', index_src))
    m = re.search(r"MODULE_BASE_VERSIONS: dict\[str, int\] = (\{[^}]*\})", index_src)
    base_ver = json.loads(m.group(1)) if m else {}
    entries = {}
    for file, sha in sorted(shas.items()):
        mid = file_id.get(file, file[:-3])
        v = vers.get(mid) or {}
        version = int(v.get("version", 1))
        prev = (old.get("modules") or {}).get(file) or {}
        if sha != base_sha.get(file) and version <= int(base_ver.get(mid, 1)):
            problems.append(f"modules/{file} changed since backupmanager {old.get('core') or ver} — raise its version "
                            f"in modules/versions.json (now {version}) and say what's new in its notes")
        elif prev and prev.get("sha256") != sha and int(prev.get("version", 0)) == version:
            problems.append(f"modules/{file} changed again — raise its version in modules/versions.json (now {version})")
        core_min = str(v.get("core_min", ver))
        # (never lower than the last committed index said: a raised core_min lives only there — the next build, or
        # CI's --check of the release commit, must keep it. Review round 7: it went back to versions.json's)
        def vt(s: str) -> tuple:
            return tuple(int(x) for x in re.findall(r"\d+", s))
        if prev.get("core_min") and vt(str(prev["core_min"])) > vt(core_min):
            core_min = str(prev["core_min"])
        # (changed in the same build as a new app version: it may use what's new in the app — never offered to an
        # older one. The review of .254: a stale core_min crashed older apps with a NameError)
        if new_core and released_sha.get(file) and released_sha[file] != sha:
            core_min = ver
        entries[file] = {"id": mid, "version": version, "sha256": sha, "core_min": core_min,
                         "notes": str(v.get("notes", ""))}
    text = json.dumps({"format": 1, "core": ver if new_core else old.get("core", ver), "modules": entries},
                      indent=1, ensure_ascii=False) + "\n"
    return index_src, text, problems


def readme_text() -> str | None:
    """README.md with its "newest releases" filled in from CHANGELOG.md (older installs read their update notes
    from the README's changelog section, so it keeps the newest ones)."""
    readme, log = ROOT / "README.md", ROOT / "CHANGELOG.md"
    if not readme.is_file() or not log.is_file():
        return None
    text = readme.read_text(encoding="utf-8")
    a, b = "<!-- recent-changes:start -->", "<!-- recent-changes:end -->"
    if a not in text or b not in text:
        return None
    blocks = re.split(r"(?m)^(?=### 20\d\d\.)", log.read_text(encoding="utf-8"))   # (a release heading only)
    recent = [blk.strip() for blk in blocks if blk.startswith("### ")][:5]
    if any(a in blk or b in blk for blk in recent):
        raise SystemExit("❌ a CHANGELOG.md entry contains a README marker (<!-- recent-changes:… -->)")
    i = text.index(a) + len(a)
    return text[:i] + "\n" + "\n\n".join(recent) + "\n" + text[text.index(b, i):]


def outputs() -> tuple[dict[Path, str], dict[str, str]]:
    """Every built file's text, and the fingerprint pieces with up-to-date fingerprints."""
    secs = sections()
    mods = {name: module_text(name, pieces) for name, pieces in secs.items() if name != MAIN}
    fixed = {p: fix_fingerprints(read(p), mods) for p in FINGERPRINT_PIECES
             if (SRC / p).is_file() and p != INDEX_PIECE}
    idx_src, idx_json, problems = addon_index(mods, read(INDEX_PIECE))
    if problems:
        raise SystemExit("❌ " + "\n❌ ".join(problems))
    fixed[INDEX_PIECE] = idx_src
    main = "".join(fixed.get(p) or read(p) for p, _ in secs[MAIN])
    files = {TARGET: main, ADDON_INDEX: idx_json}
    files.update({MODULES / f"{name}.py": text for name, text in mods.items()})
    rd = readme_text()
    if rd is not None:
        files[ROOT / "README.md"] = rd
    return files, fixed


def split(text: str, pieces: list[tuple[str, str]], label: str) -> dict[str, str]:
    """Cut a file at each piece's anchor, in order."""
    lines = text.splitlines(keepends=True)
    starts, pos = [], 0
    for n, (name, anchor) in enumerate(pieces):
        if n == 0:
            starts.append(0)
            continue
        for i in range(pos + 1, len(lines)):
            if lines[i].rstrip("\n") == anchor:
                # also take the comment lines right above it (the "# ====" bar of a banner)
                j = i
                while j - 1 > pos and lines[j - 1].strip().startswith("#") and not any(
                        c.isalnum() for c in lines[j - 1]):
                    j -= 1
                starts.append(j)
                pos = i
                break
        else:
            raise SystemExit(f"❌ can't find where {name} starts in {label} — its first line was:\n   {anchor}\n"
                             f"   If you renamed that line, change it in src/PARTS too.")
    starts.append(len(lines))
    return {name: "".join(lines[starts[k]:starts[k + 1]]) for k, (name, _) in enumerate(pieces)}


def split_module(name: str, pieces: list[tuple[str, str]], text: str) -> dict[str, str]:
    head = MOD_HEAD.format(name=name, about=sections.about[name])
    if not text.startswith(head):
        raise SystemExit(f"❌ modules/{name}.py: its first lines were changed — they're written by the build")
    body = text[len(head):]
    lib = [p for p in pieces if not p[0].startswith("app/")]
    app = [p for p in pieces if p[0].startswith("app/")]
    out = {}
    if app:
        if MOD_CLASS not in body or not body.endswith(MOD_FOOT):
            raise SystemExit(f"❌ modules/{name}.py: the class line or the last line was changed")
        body, _, rest = body.partition(MOD_CLASS)
        out.update(split(rest[:-len(MOD_FOOT)], app, f"modules/{name}.py"))
    out.update(split(body, lib, f"modules/{name}.py"))
    return out


def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--check":
        files, _ = outputs()
        bad = [p.relative_to(ROOT) for p, text in files.items()
               if not p.is_file() or p.read_text(encoding="utf-8") != text]
        if not bad:
            print("✅ backupmanager.py and the built modules match src/ (fingerprints too)")
            return 0
        print(f"❌ differ from src/: {', '.join(map(str, bad))}\n"
              "   Edited src/ or a hand-written module?  run: python3 tools/build.py\n"
              "   Edited backupmanager.py / a built module?  run: python3 tools/build.py --split")
        return 1
    if arg == "--split":
        secs = sections()
        pieces = split(TARGET.read_text(encoding="utf-8"), secs[MAIN], "backupmanager.py")
        for name, ps in secs.items():
            if name != MAIN and (MODULES / f"{name}.py").is_file():
                pieces.update(split_module(name, ps, (MODULES / f"{name}.py").read_text(encoding="utf-8")))
        changed = 0
        for name, body in pieces.items():
            p = SRC / name
            if not p.exists() or p.read_text(encoding="utf-8") != body:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body, encoding="utf-8")
                changed += 1
        print(f"✅ src/ updated ({changed} piece(s) changed) — now run python3 tools/build.py for the fingerprints")
        return 0
    if arg:
        print(__doc__)
        return 2
    for name, anchor in [x for ps in sections().values() for x in ps]:
        _, a = anchor_of(read(name).splitlines(keepends=True))
        if a != anchor:
            print(f"❌ the first line of src/{name} changed — update its line in src/PARTS to:\n   {a}")
            return 1
    files, fixed = outputs()
    for piece, text in fixed.items():
        if text != read(piece):
            (SRC / piece).write_text(text, encoding="utf-8")
    for p, text in files.items():
        if not p.is_file() or p.read_text(encoding="utf-8") != text:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
    built = [p.name for p in files if p != TARGET]
    print("✅ backupmanager.py built from src/" + (f" (+ modules: {', '.join(built)})" if built else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
