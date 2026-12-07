#!/usr/bin/env python3
"""Build backupmanager.py from the pieces in src/ — or cut it back into them.

backupmanager.py is shipped as ONE file on purpose: it installs with a single download, updates
itself by swapping that one file, and can be copied to a rescue machine and run. For reading and
reviewing, the same code is kept in src/ as a few dozen pieces, listed in order in src/PARTS.
Joining the pieces gives back backupmanager.py byte for byte.

  python3 tools/build.py            src/ → backupmanager.py
  python3 tools/build.py --check    fail if backupmanager.py and src/ differ (CI runs this)
  python3 tools/build.py --split    backupmanager.py → src/ (after editing the big file directly)

Edit whichever you like; run the matching command before committing so both stay the same.
The pieces are plain slices of the file, not separate Python modules: the ones in src/app/ are
methods of BackupManagerApp, so they start indented.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TARGET = ROOT / "backupmanager.py"


def parts() -> list[tuple[str, str]]:
    """(file, anchor) per piece. The anchor is the piece's first line that has words in it."""
    out = []
    for line in (SRC / "PARTS").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, anchor = line.partition("\t")
            out.append((name, anchor))
    return out


def anchor_of(lines: list[str]) -> tuple[int, str]:
    for i, l in enumerate(lines):
        if any(c.isalnum() for c in l):
            return i, l.rstrip("\n")
    raise SystemExit("a piece has no text in it")


def joined() -> str:
    return "".join((SRC / name).read_text(encoding="utf-8") for name, _ in parts())


def split(text: str) -> dict[str, str]:
    """Cut the big file at each piece's anchor, in order."""
    lines = text.splitlines(keepends=True)
    starts, pos = [], 0
    for n, (name, anchor) in enumerate(parts()):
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
            raise SystemExit(f"❌ can't find where {name} starts — its first line was:\n   {anchor}\n"
                             f"   If you renamed that line, change it in src/PARTS too.")
    starts.append(len(lines))
    return {name: "".join(lines[starts[k]:starts[k + 1]]) for k, (name, _) in enumerate(parts())}


def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--check":
        if joined() == TARGET.read_text(encoding="utf-8"):
            print("✅ backupmanager.py matches src/")
            return 0
        print("❌ backupmanager.py and src/ differ.\n"
              "   Edited src/?             run: python3 tools/build.py\n"
              "   Edited backupmanager.py? run: python3 tools/build.py --split")
        return 1
    if arg == "--split":
        text = TARGET.read_text(encoding="utf-8")
        pieces = split(text)
        assert "".join(pieces.values()) == text
        changed = 0
        for name, body in pieces.items():
            p = SRC / name
            if not p.exists() or p.read_text(encoding="utf-8") != body:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body, encoding="utf-8")
                changed += 1
        print(f"✅ src/ updated from backupmanager.py ({changed} piece(s) changed)")
        return 0
    if arg:
        print(__doc__)
        return 2
    for name, _ in parts():
        body = (SRC / name).read_text(encoding="utf-8")
        _, a = anchor_of(body.splitlines(keepends=True))
        if a != dict(parts())[name]:
            print(f"❌ the first line of src/{name} changed — update its line in src/PARTS to:\n   {a}")
            return 1
    TARGET.write_text(joined(), encoding="utf-8")
    print("✅ backupmanager.py built from src/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
