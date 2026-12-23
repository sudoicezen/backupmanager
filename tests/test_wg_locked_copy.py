"""A WireGuard device's config, locked with a password to send by email, and opened again by 📥 Import Config…
(owner, 2026-12-22: "couldn't we just tar it with a password?" - gpg, AES-256; the password is told by phone, never
in the same email)."""
import os
import shutil
import stat
import subprocess

import pytest

from conftest import SECRET_MARK, load_bm
from test_round8_remote_app import _answers, _bare

BM = load_bm()
pytestmark = pytest.mark.skipif(not shutil.which("gpg"), reason="needs gpg")

CONF = ("[Interface]\nPrivateKey = cGFwYS1kZXZpY2Uta2V5LW9ubHktZm9yLXRoZS10ZXN0cz0=\nAddress = 10.8.0.5/32\n"
        "[Peer]\nPublicKey = c2VydmVyLWtleS1vbmx5LWZvci10aGUtdGVzdHMtLS0tPQ==\nAllowedIPs = 10.8.0.0/24\n"
        "Endpoint = vpn.example.invalid:51820\n")


def _lock_through_the_windows(app, monkeypatch, conf, dest, password):
    """Press the way a person does: the device's config window → 📤 → 🔒 → Save."""
    monkeypatch.setattr(BM, "wg_lock_words", lambda n=7: password)
    shown = []
    monkeypatch.setattr(app, "_show_text", lambda title, text: shown.append(text))
    app._wg_peer_offer("Device 'dad' added", conf.read_text(), "dad", str(conf))
    _modal, cb = app.windows[-1]
    cb({})                                                     # 📤 QR code / locked copy…
    menu, cb = app.windows[-1]
    pick = [i for i, (label, _v) in enumerate(menu.items) if label.startswith("🔒")]
    assert pick, menu.items
    cb(str(pick[0]))
    form, cb = app.windows[-1]
    assert form.validate(_answers(form, dest=str(dest)[:-4])) == "The file name must end with .gpg."
    assert form.validate(_answers(form, dest=str(dest))) is None
    cb(_answers(form, dest=str(dest)))
    return shown


def test_a_locked_copy_opens_with_its_password_only(monkeypatch, tmp_path):
    app = _bare(monkeypatch, wg_tunnels=[])
    conf = tmp_path / "wg0-dad.conf"
    conf.write_text(CONF)
    dest = tmp_path / "out" / "wg0-dad.conf.gpg"
    dest.parent.mkdir()
    pw = f"apple {SECRET_MARK} river"       # (the guard in conftest fails the test if it reaches a command line)
    shown = _lock_through_the_windows(app, monkeypatch, conf, dest, pw)
    assert dest.is_file() and stat.S_IMODE(dest.stat().st_mode) == 0o600
    data = dest.read_bytes()
    assert b"PrivateKey" not in data and b"cGFwYS1k" not in data            # (locked: the key isn't readable in it)
    assert shown and pw in shown[0] and "never in the same email" in shown[0] and "gpg -d wg0-dad.conf.gpg" in shown[0], shown
    assert conf.read_text() == CONF                                            # (the device's own file is left as it was)

    # 📥 Import: with its password it reads like the plain file; without, or with a wrong one, it says so
    assert BM.wg_read_conf_file(str(dest), pw) == (CONF, "")
    assert "type the password" in BM.wg_read_conf_file(str(dest), "")[1]
    assert BM.wg_read_conf_file(str(dest), "apple pear river")[1].startswith("Wrong password")
    assert not [p for p in BM.CONFIG_DIR.iterdir() if p.name.startswith(".bm-wg-open-")]   # (the opened copy is gone)

    # the plain gpg command shown for a computer without the app opens it too
    r = subprocess.run(["gpg", "--homedir", str(tmp_path), "--batch", "--pinentry-mode", "loopback", "--passphrase-fd", "0",
                        "-d", str(dest)], input=pw + "\n", capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and r.stdout == CONF, r.stderr

    # a file that's there already is never overwritten
    form_dest = dest
    app._wg_peer_lock("dad", str(conf))
    form, _cb = app.windows[-1]
    assert "is there already" in form.validate(_answers(form, dest=str(form_dest)))


def test_import_takes_a_locked_file_the_whole_way(monkeypatch, tmp_path):
    app = _bare(monkeypatch, wg_tunnels=[])
    monkeypatch.setattr(BM, "wg_ssh_client", lambda: "")
    monkeypatch.setattr(BM, "wg_pubkey", lambda p: "PUB")
    done = []
    monkeypatch.setattr(app, "_wg_finish_new", lambda t, priv, start, boot, fw, note: done.append((t, priv, note)))
    conf = tmp_path / "home.conf"
    conf.write_text(CONF)
    locked = tmp_path / "home.conf.gpg"
    ok, err = BM.wg_lock_conf(conf, locked, "kettle moose")
    assert ok, err
    app._wg_import()
    form, cb = app.windows[-1]
    assert "type the password" in form.validate(_answers(form, file=str(locked)))
    assert form.validate(_answers(form, file=str(locked), pw="kettle goose")).startswith("Wrong password")
    v = _answers(form, file=str(locked), pw="kettle moose", start=False, boot=False)
    assert form.validate(v) is None
    cb(v)
    t, priv, note = done[-1]
    assert t["name"] == "home" and priv.startswith("cGFwYS1k") and t["address"] == "10.8.0.5/32", t      # (not "home.conf")
    assert "the email it came with" in note
    # a plain .conf still imports as before, and its name rule didn't change
    assert BM.wg_import_name("/x/my-vpn.conf") == "my-vpn" and BM.wg_import_name("/x/vpn.txt") == "vpn"
    assert BM.wg_import_name("/x/Dad VPN.conf.gpg") == "DadVPN"
    assert not os.listdir(BM.CONFIG_DIR) or not [p for p in os.listdir(BM.CONFIG_DIR) if p.startswith(".bm-wg-open-")]


def test_the_password_words_are_plain_and_many():
    w = BM.WG_LOCK_WORDS
    assert len(w) == 256 and len(set(w)) == 256 and all(x.isalpha() and x.islower() for x in w)
    a, b = BM.wg_lock_words(), BM.wg_lock_words()
    assert len(a.split()) == 7 and a != b and set(a.split()) <= set(w)
