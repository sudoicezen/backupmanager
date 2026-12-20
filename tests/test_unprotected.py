"""What no backup covers: containers that are stopped have data too, and no answer from Docker isn't "no containers"."""
import json

import pytest
from conftest import load_bm

BM = load_bm()


def _docker(monkeypatch, ps, inspect):
    asked = []

    def run(cmd, **_k):
        asked.append(cmd)
        return ps if cmd[1] == "ps" else inspect if cmd[1] == "inspect" else (1, "")
    monkeypatch.setattr(BM, "_run_quiet", run)
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/usr/bin/docker" if n == "docker" else None)
    return asked


def _box(name, running, *sources):
    return {"Name": f"/{name}", "State": {"Running": running}, "Mounts": [{"Type": "bind", "Source": str(s)} for s in sources]}


def test_a_stopped_containers_data_counts(monkeypatch, tmp_path):
    (tmp_path / "on").mkdir()
    (tmp_path / "off").mkdir()
    asked = _docker(monkeypatch, (0, "a\nb\n"), (0, json.dumps([_box("app", True, tmp_path / "on"), _box("old", False, tmp_path / "off")])))
    rows = {r["path"]: r for r in BM.find_unprotected({}, [], set())}
    assert rows[str(tmp_path / "off")]["why"] == "data of container old (stopped)"
    assert rows[str(tmp_path / "on")]["why"] == "data of container app"
    assert ["docker", "ps", "-aq"] in asked and not any(r.get("unseen") for r in rows.values())
    rows = {r["path"] for r in BM.find_unprotected({}, [str(tmp_path)], set())}
    assert not any(p.startswith(str(tmp_path)) for p in rows), "covered by a job"


@pytest.mark.parametrize("ps,inspect", [((1, "Cannot connect to the Docker daemon"), (0, "[]")), ((0, "a"), (1, "permission denied")),
                                        ((0, "a"), (0, "not json"))])
def test_no_answer_is_said(monkeypatch, ps, inspect):
    _docker(monkeypatch, ps, inspect)
    row = [r for r in BM.find_unprotected({}, [], set()) if r.get("unseen")]
    assert len(row) == 1 and "couldn't look" in row[0]["why"] and row[0]["path"] == "Docker containers"
    assert not [r for r in BM.find_unprotected({"recovery_ignore": ["Docker containers"]}, [], set()) if r.get("unseen")]


def test_no_containers_is_fine(monkeypatch):
    _docker(monkeypatch, (0, ""), (1, "never asked"))
    assert not [r for r in BM.find_unprotected({}, [], set()) if r.get("unseen")]


async def test_its_menu_offers_no_backup_of_it(bm):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        app._table_row = lambda _t, _r: {"path": "Docker containers", "unseen": "docker", "holds_backups": [], "partly": [], "why": ""}
        assert [x for x, _f in app._rec_missing_menu()] == ["🔄 Look again", "🙈 Don't say this again"]
