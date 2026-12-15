"""Nothing downloaded is run, installed or used without being checked first (review of 2026-12-15: rest-server's
download and the rehearsal's cloud image went straight in). Every curl / wget that saves a file or feeds a shell must
be followed — within a few lines — by a checksum or signature check, or carry a `download-ok:` note saying why it
needn't (a webhook's reply, a page read for a version number, a developer tool)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [*sorted((ROOT / "src").rglob("*.py")), ROOT / "modules" / "container_common.py",
         *sorted((ROOT / "modules").glob("plugin_*.py")), *sorted((ROOT / "tools").glob("*.sh"))]
FETCH = re.compile(r"\b(curl|wget)\b")
SAVES = re.compile(r"(\s-o\s|\s-O\s|--output|\|\s*(sudo\s+)?(ba)?sh\b|\|\s*sudo\b|\|\s*tar\b)")
TO_NOWHERE = re.compile(r"-[oO]\s+/dev/null")
CHECKED = re.compile(r"sha256sum\s+-c|sha512sum\s+-c|gpg\s+--verify|ssh-keygen\s+-Y\s+verify|minisign\s+-V")


def test_every_download_is_checked_before_use():
    bad = []
    for f in FILES:
        lines = f.read_text(errors="replace").splitlines()
        for i, line in enumerate(lines):
            if not FETCH.search(line) or not SAVES.search(line) or TO_NOWHERE.search(line):
                continue
            near = "\n".join(lines[max(0, i - 3):i + 12])
            if CHECKED.search(near) or "download-ok:" in near:
                continue
            bad.append(f"{f.relative_to(ROOT)}:{i + 1}: {line.strip()[:120]}")
    assert not bad, "A download used without a checksum / signature check (or a `download-ok:` note why):\n" + \
        "\n".join(bad)


def test_no_pipe_from_the_internet_into_a_root_shell():
    pipe = re.compile(r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba)?sh\b")
    bad = [f"{f.relative_to(ROOT)}:{n}" for f in FILES
           for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1) if pipe.search(line)]
    assert not bad, bad
