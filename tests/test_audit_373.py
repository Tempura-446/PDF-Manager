# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The bugs found by the audit before 3.7.3 (what the app does without its interface)."""

import hashlib
import http.client
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from pdfmanager import core


def pictures(path):
    """The widths of the pictures anywhere in the file."""
    with pikepdf.open(path) as pdf:
        return {int(o.Width) for o in pdf.objects if isinstance(o, Stream) and o.get("/Subtype") == Name.Image}


@pytest.fixture
def shared_pictures(tmp_path):
    """Three pages with one list of pictures between them: page 1 shows A,
    page 2 shows B, and page 3 shows C through a form without a list of its own."""
    pdf = pikepdf.new()
    names = {}
    for name, width in (("/A", 10), ("/B#20B", 20), ("/C", 30)):
        names[name.replace("#20", " ")] = pdf.make_indirect(Stream(
            pdf, bytes([width]) * (width * width * 3), Type=Name.XObject, Subtype=Name.Image, Width=width,
            Height=width, ColorSpace=Name.DeviceRGB, BitsPerComponent=8))
    names["/Form"] = pdf.make_indirect(Stream(pdf, b"/C Do", Type=Name.XObject, Subtype=Name.Form,
                                              BBox=Array([0, 0, 1, 1])))
    names["/Unused"] = pdf.make_indirect(Stream(pdf, b"(secret) Tj", Type=Name.XObject, Subtype=Name.Form,
                                                BBox=Array([0, 0, 1, 1])))
    listed = pdf.make_indirect(Dictionary(XObject=Dictionary(names)))
    for draws in (b"/A Do", b"/B#20B Do", b"/Form Do"):
        page = pdf.add_blank_page(page_size=(200, 200))
        page.obj.Resources = listed
        page.obj.Contents = pdf.make_stream(b"q 100 0 0 100 0 0 cm " + draws + b" Q")
    path = tmp_path / "shared.pdf"
    pdf.save(path)
    return path


def test_a_removed_pages_pictures_go_with_it(shared_pictures, tmp_path):
    out = tmp_path / "out.pdf"
    core.delete_pages(shared_pictures, out, "2")
    assert pictures(out) == {10, 30}
    core.select_pages(shared_pictures, out, "2")
    assert pictures(out) == {20}
    parts = core.split(shared_pictures, tmp_path / "parts", every=1)
    assert [pictures(p) for p in parts] == [{10}, {20}, {30}]
    parts = core.split(shared_pictures, tmp_path / "sized", max_size=1400)
    assert len(parts) > 1 and sum(len(pictures(p)) for p in parts) == 3
    core.merge([(shared_pictures, "3"), (shared_pictures, "1")], out)
    assert pictures(out) == {10, 30}
    with pikepdf.open(out) as pdf:
        assert "/C" in pdf.pages[0].Resources.XObject and "/A" in pdf.pages[1].Resources.XObject


def test_all_pages_kept_leaves_the_lists_alone(shared_pictures, tmp_path):
    out = tmp_path / "out.pdf"
    core.select_pages(shared_pictures, out, "3,2,1")
    assert pictures(out) == {10, 20, 30}
    with pikepdf.open(out) as pdf:
        assert all(len(page.Resources.XObject) == 5 for page in pdf.pages)


def article(pdf, pages, listed):
    """An article over ``pages``, that its thread's chain only knows ``listed`` of."""
    thread = pdf.make_indirect(Dictionary(I=Dictionary(Title=String("Story"))))
    beads = {n: pdf.make_indirect(Dictionary(T=thread, R=Array([0, 0, 9, 9]), P=pdf.pages[n].obj)) for n in pages}
    for a, b in zip(listed, [*listed[1:], listed[0]]):
        beads[a].N, beads[b].V = beads[b], beads[a]
    thread.F = beads[listed[0]]
    for n in pages:
        pdf.pages[n].obj.B = Array([beads[n]])
    pdf.Root.Threads = Array([thread])


@pytest.mark.parametrize("listed, kept", [([0], 0), ([0, 1, 2], 2)])
def test_pages_can_be_taken_out_of_a_pdf_with_articles(tmp_path, listed, kept):
    """An article whose chain misses one of its own pages stopped Delete, Extract and Split."""
    pdf = pikepdf.new()
    for _ in range(3):
        pdf.add_blank_page(page_size=(200, 200))
    article(pdf, [0, 1, 2], listed)
    pdf.save(tmp_path / "in.pdf")
    out = tmp_path / "out.pdf"
    core.delete_pages(tmp_path / "in.pdf", out, "1")
    with pikepdf.open(out) as done:
        assert len(done.pages) == 2
        assert len([p for p in done.pages if "/B" in p.obj]) == kept  # (a whole article stays one)
    core.merge([(tmp_path / "in.pdf", "2-3"), tmp_path / "in.pdf"], out)
    with pikepdf.open(out) as done:
        assert len(done.pages) == 5
    assert len(core.split(tmp_path / "in.pdf", tmp_path / "parts", every=1)) == 3


def test_a_pictures_own_details_dont_keep_the_word(tmp_path):
    """A drawing program's picture carries details (XMP) of its own."""
    from pdfmanager import redact

    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(300, 200))
    page.obj.Resources = Dictionary(Font=Dictionary(F=Dictionary(
        Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica)), XObject=Dictionary())
    for name, said in (("/X", "Smith &amp; Sons".encode()), ("/Y", "Müller".encode()), ("/Z", b"a tree")):
        xmp = pdf.make_stream(b"<x:xmpmeta><dc:title>" + said + b"</dc:title></x:xmpmeta>", Type=Name.Metadata, Subtype=Name.XML)
        page.obj.Resources.XObject[name] = pdf.make_indirect(Stream(
            pdf, b"0 0 9 9 re f", Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 9, 9]), Metadata=xmp))
    page.obj.Contents = pdf.make_stream(b"BT /F 12 Tf 20 100 Td (Smith & Sons and M\xfcller) Tj ET /X Do /Y Do /Z Do")
    page.obj.Resources.Font.F.Encoding = Name.WinAnsiEncoding
    path, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    pdf.save(path)
    words = ["Smith & Sons", "Müller"]
    seen = redact.check_redacted(path, words)
    assert {f["what"] for f in seen["found"] if "details of a picture" in f["where"]} == set(words)
    report = redact.redact(path, out, terms=words)
    assert report.proof["status"] == redact.STATUS_CLEAN, report.proof
    with pikepdf.open(out) as done:
        assert ["/Metadata" in done.pages[0].Resources.XObject[n] for n in ("/X", "/Y", "/Z")] == [False, False, True]


# ---- saving -------------------------------------------------------------------------

def test_a_file_with_a_very_long_name_can_be_saved(tmp_path):
    from pdfmanager.server.common import _replace_file

    path = tmp_path / ("n" * 251 + ".pdf")
    path.write_bytes(b"old")
    _replace_file(path, b"new")
    assert path.read_bytes() == b"new" and [p.name for p in tmp_path.iterdir()] == [path.name]
    pdf, data = pikepdf.new(), io.BytesIO()
    pdf.add_blank_page()
    pdf.save(data)
    path.write_bytes(data.getvalue())
    core.rotate(path, path, 90)
    assert [p.name for p in tmp_path.iterdir()] == [path.name]


@pytest.mark.skipif(not hasattr(os, "listxattr"), reason="(Linux's own way to keep tags; the Mac's has its own test)")
def test_saving_keeps_a_files_tags(tmp_path):
    from pdfmanager.server.common import _replace_file

    path = tmp_path / "a.pdf"
    path.write_bytes(b"old")
    try:
        os.setxattr(path, "user.xdg.tags", b"Taxes")
    except OSError:
        pytest.skip("this disk keeps no tags")
    _replace_file(path, b"new")
    assert os.getxattr(path, "user.xdg.tags") == b"Taxes"


@pytest.mark.skipif(sys.platform != "darwin", reason="Finder tags")
def test_saving_keeps_finder_tags(tmp_path):
    from pdfmanager.server.common import _replace_file

    path = tmp_path / "a.pdf"
    path.write_bytes(b"old")
    subprocess.run(["xattr", "-w", "com.apple.metadata:kMDItemComment", "Taxes", path], check=True)
    _replace_file(path, b"new")
    said = subprocess.run(["xattr", "-p", "com.apple.metadata:kMDItemComment", path], check=True, capture_output=True)
    assert said.stdout.strip() == b"Taxes" and path.read_bytes() == b"new"


@pytest.mark.skipif(sys.platform == "win32", reason="Mac and Linux permissions")
def test_a_made_file_has_the_usual_permissions(tmp_path):
    """The tools' results could only be read by whoever made them, also in a shared folder."""
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.save(tmp_path / "in.pdf")  # (an ordinary file)
    usual = (tmp_path / "in.pdf").stat().st_mode
    core.rotate(tmp_path / "in.pdf", tmp_path / "out.pdf", 90)
    assert (tmp_path / "out.pdf").stat().st_mode == usual
    (tmp_path / "out.pdf").chmod(0o640)
    core.rotate(tmp_path / "in.pdf", tmp_path / "out.pdf", 180)
    assert (tmp_path / "out.pdf").stat().st_mode & 0o777 == 0o640  # its own are kept
    link = tmp_path / "link.pdf"
    link.symlink_to(tmp_path / "out.pdf")
    core.rotate(tmp_path / "in.pdf", link, 270)
    assert link.is_symlink()
    with pikepdf.open(tmp_path / "out.pdf") as done:
        assert done.pages[0].Rotate == 270


# ---- text comments ------------------------------------------------------------------

@pytest.mark.parametrize("da, channel", [("/Helv 14 Tf 0 0 1 rg", 2), ("1 0 0 rg /Helv 14 Tf", 0), ("0 1 1 0 k /Helv 14 Tf", 0)])
def test_a_text_comment_brought_in_keeps_its_colour(tmp_path, da, channel):
    import pypdfium2

    from pdfmanager import comments

    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(300, 200))
    pdf.save(tmp_path / "plain.pdf")
    page.obj.Annots = Array([pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.FreeText, Rect=Array([20, 80, 280, 120]), Contents="Hello comment", DA=da, F=4))])
    pdf.save(tmp_path / "a.pdf")
    comments.export_xfdf(tmp_path / "a.pdf", tmp_path / "x.xfdf")
    comments.import_xfdf(tmp_path / "plain.pdf", tmp_path / "x.xfdf", tmp_path / "out.pdf")
    with pikepdf.open(tmp_path / "out.pdf") as done:
        assert "/C" not in done.pages[0].Annots[0]
    picture = pypdfium2.PdfDocument(tmp_path / "out.pdf")[0].render(scale=2).to_pil().convert("RGB")
    ink = [p for _, p in picture.getcolors(1 << 20) if min(p) < 60]
    assert ink and all(max(p) == p[channel] for p in ink)


# ---- messages, language packs, search -----------------------------------------------

def test_messages_name_the_file_not_where_it_is(tmp_path):
    from pdfmanager.server.operations.repair import _tidy
    from pdfmanager.server.operations.runner import run_operation

    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.save(tmp_path / "a.pdf")
    with pytest.raises(Exception, match=r"^nothing to upgrade: a\.pdf isn't protected"):
        run_operation("upgrade-protection", [tmp_path / "a.pdf"], {}, None, {}, tmp_path, [])
    work = tmp_path / "work"
    for inside in ("a.pdf", "in/000/a.pdf", "in/o001/a.pdf", "mended/000/a.pdf", "out/a.pdf", "out/002/a.pdf"):
        assert _tidy(f"{work / inside} is odd", work) == "a.pdf is odd"


@pytest.mark.parametrize("name, data", [("notes.docx", b"not an archive"), ("cut.zip", b"PK\x03\x04" + b"\x00" * 40)])
def test_a_wrong_file_as_language_pack_is_said(tmp_path, name, data):
    from pdfmanager import i18n

    (tmp_path / name).write_bytes(data)
    for install in (i18n.install_pack_from_zip, i18n.install_argos_model_zip):
        with pytest.raises(core.PdfManagerError, match="isn't a language pack"):
            install(tmp_path / name)


@pytest.mark.parametrize("words", ["\x00", "\x00word", "\x01\x02", "wo\x00rd"])
def test_searching_for_odd_characters_ends(tmp_path, words):
    """PDFium takes a NUL for the end of the words, and looking for nothing never ended."""
    code = ("import sys, json; from pdfmanager import turborender as t; w = json.loads(sys.argv[2]); "
            "print(t.search_page_text(sys.argv[1], 1, w)['count'], t.find_next_page(sys.argv[1], 1, w)['found'])")
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(200, 100))
    pdf.pages[0].obj.Resources = Dictionary(Font=Dictionary(F=Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica)))
    pdf.pages[0].obj.Contents = pdf.make_stream(b"BT /F 12 Tf 20 50 Td (a word here) Tj ET")
    pdf.save(tmp_path / "a.pdf")
    done = subprocess.run([sys.executable, "-c", code, str(tmp_path / "a.pdf"), json.dumps(words)],
                          capture_output=True, text=True, timeout=60, check=True)
    assert done.stdout.split() == (["1", "True"] if "wo" in words else ["0", "False"])


# ---- odd requests -------------------------------------------------------------------

@pytest.fixture
def app():
    from pdfmanager import gui

    srv, _ = gui.make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def server(app):
    return app.server_address[1], app.token


def ask(port, method, path, body=None, **headers):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request(method, path, body, headers)
        res = conn.getresponse()
        return res.status, res.read()
    finally:
        conn.close()


def test_odd_requests_get_an_answer(server):
    from pdfmanager import gui

    port, token = server
    for path in gui.Handler._POST_EXACT_ROUTES:
        if path in ("/api/quit", "/api/restart", *gui.Handler._POST_NO_BODY):
            continue
        status, data = ask(port, "POST", path, b"[1, 2]", **{"X-Pdfm-Token": token})
        assert status < 500, (path, status, data)
    odd = {"X-Pdfm-Token": "Žluť".encode()}
    assert ask(port, "GET", "/api/recent", **odd)[0] == 403
    assert ask(port, "POST", "/api/run", b"", **odd)[0] == 403
    assert ask(port, "POST", "/api/bye?token=%C5%BD", b"")[0] == 403


def test_an_unexpected_fault_on_a_get_is_answered(server, monkeypatch):
    from pdfmanager import gui

    port, token = server
    monkeypatch.setattr(gui.Handler, "_get_operations", lambda self: {}["x"])
    status, data = ask(port, "GET", "/api/operations", **{"X-Pdfm-Token": token})
    assert status == 500 and b"Something went wrong" in data


# ---- the administrator's update folder ----------------------------------------------

def test_a_fault_halfway_through_a_file_doesnt_end_up_in_it(server, app, tmp_path, monkeypatch):
    path = tmp_path / "big.pdf"
    path.write_bytes(b"%PDF-1.4\n" + b"x" * ((1 << 20) + 100))
    ident = app.RequestHandlerClass.opened.add(path)
    real = Path.open
    opened = []

    def gone(self, *args, **kwargs):  # the drive goes away after the first piece
        if self.name == "big.pdf" and args == ("rb",):
            opened.append(1)
            if len(opened) > 1:
                raise OSError("the drive is gone")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", gone)
    conn = http.client.HTTPConnection("127.0.0.1", app.server_address[1], timeout=20)
    conn.request("GET", f"/api/file/{ident}", headers={"X-Pdfm-Token": app.token})
    answer = conn.getresponse()
    assert answer.status == 200
    with pytest.raises(http.client.IncompleteRead) as cut:
        answer.read()
    assert b"HTTP/1" not in cut.value.partial and b"error" not in cut.value.partial
    conn.close()


@pytest.fixture
def update_folder(tmp_path, monkeypatch):
    """An administrator's folder with two releases, on a computer that may not use the network."""
    from pdfmanager import policy, relsign, update

    folder = tmp_path / "updates"
    folder.mkdir()
    private, public = relsign.generate_keypair()
    monkeypatch.setattr(relsign, "RELEASE_PUBLIC_KEY", public)
    for version in ("98.0.0", "99.10.0", "99.9.0"):
        for name in (f"ZPDF-{version}-windows.zip", f"ZPDF-{version}-windows-standalone.zip",
                     f"ZPDF-{version}-macos.dmg", f"zpdf_{version}_amd64.deb"):
            data = f"{name} content".encode()
            (folder / name).write_bytes(data)
            checksum = f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode()
            (folder / (name + ".sha256")).write_bytes(checksum)
            (folder / (name + ".sig")).write_text(relsign.sign_checksum(checksum, private))
    (folder / "ZPDF-100.0.0-windows.zip").write_bytes(b"no checksum: not offered")
    rules = tmp_path / "policy.json"
    rules.write_text(json.dumps({"offline_update_dir": str(folder), "disable_network": True}))
    monkeypatch.setenv("ZPDF_POLICY_FILE", str(rules))
    policy.clear_cache()
    monkeypatch.setattr(update.urllib.request, "urlopen", lambda *a, **k: pytest.fail("asked the internet"))
    monkeypatch.setattr(update, "how_installed", lambda: "frozen")
    yield folder, rules
    monkeypatch.undo()
    policy.clear_cache()


def test_updates_come_from_the_administrators_folder(update_folder, tmp_path):
    from pdfmanager import update

    folder, _ = update_folder
    seen = update.check(force=True)
    assert (seen["latest"], seen["available"], seen["error"], seen["from_folder"]) == ("99.10.0", True, None, True)
    assert update.check()["latest"] == "99.10.0"  # (remembered)
    made = update.download_standalone_release(tmp_path / "got")
    assert made["version"] == "99.10.0" and Path(made["path"]).read_bytes() == (folder / made["asset"]).read_bytes()


def test_a_changed_file_in_the_folder_is_refused(update_folder, tmp_path):
    from pdfmanager import update

    folder, _ = update_folder
    for path in folder.glob("*99.10.0*"):
        if path.suffix not in (".sha256", ".sig"):
            path.write_bytes(b"something else")
    with pytest.raises(core.PdfManagerError):
        update.download_standalone_release(tmp_path / "got")
    assert not list((tmp_path / "got").glob("*") if (tmp_path / "got").exists() else ())


def test_an_unsigned_release_in_the_folder_is_refused(update_folder, tmp_path):
    from pdfmanager import update

    folder, _ = update_folder
    for path in folder.glob("*.sig"):
        path.unlink()
    with pytest.raises(core.PdfManagerError, match="no signature"):
        update.download_standalone_release(tmp_path / "got")


def test_a_missing_folder_and_updates_turned_off_are_said(update_folder):
    from pdfmanager import policy, update

    folder, rules = update_folder
    rules.write_text(json.dumps({"offline_update_dir": str(folder) + "-gone", "disable_network": True}))
    policy.clear_cache()
    assert "can't be reached" in update.check(force=True)["error"]
    rules.write_text(json.dumps({"offline_update_dir": str(folder), "disable_updates": True}))
    policy.clear_cache()
    assert "disabled" in update.check(force=True)["error"]
    rules.write_text(json.dumps({"disable_network": True}))
    policy.clear_cache()
    assert "disabled" in update.check(force=True)["error"]


# ---- phones on the Wi-Fi ------------------------------------------------------------

def reach(address, port, token, method="GET", path="/api/companion/library", body=None):
    conn = http.client.HTTPConnection(address, port, timeout=10)
    try:
        conn.request(method, path, body, {"X-Pdfm-Token": token})
        return conn.getresponse().status
    except OSError:
        return None  # nobody's there
    finally:
        conn.close()


def test_phones_can_be_allowed_while_the_app_runs(server, monkeypatch):
    """The installed app was never reachable from a phone: it could only be started that way."""
    from pdfmanager import gui

    mine = gui._detect_lan_ip()
    if not mine:
        pytest.skip("this computer isn't on a network")
    port, token = server
    if reach(mine, port, token) is not None:
        pytest.skip("this computer passes its network address on to itself")

    def allow(on):
        status, data = ask(port, "POST", "/api/companion/allow", json.dumps({"on": on}), **{"X-Pdfm-Token": token})
        assert status == 200, data
        return json.loads(data)

    assert json.loads(ask(port, "GET", "/api/companion/info", **{"X-Pdfm-Token": token})[1])["lan_enabled"] is False
    seen = allow(True)
    assert seen["lan_enabled"] and seen["on_network"] and seen["mobile_drop_url"].startswith(f"http://{mine}:")
    there = int(seen["mobile_drop_url"].split(":")[2].split("/")[0])
    assert allow(True) == seen  # (asked twice)
    phone = http.client.HTTPConnection(mine, there, timeout=10)  # a phone that stays connected
    phone.request("GET", "/api/companion/library", headers={"X-Pdfm-Token": token})
    res = phone.getresponse()
    assert res.status == 200 and res.read()
    assert reach(mine, there, "wrong") == 403
    assert reach(mine, there, token, path="/api/settings") == 403  # this computer's own business
    assert reach(mine, there, token, "POST", "/api/companion/allow", b'{"on": false}') == 403
    assert reach("127.0.0.1", port, token) == 200

    assert allow(False)["lan_enabled"] is False
    assert reach(mine, there, token) is None
    try:
        phone.request("GET", "/api/companion/library", headers={"X-Pdfm-Token": token})
        assert phone.getresponse().status == 403
    except (OSError, http.client.HTTPException):
        pass  # (closed)
    phone.close()
    assert reach("127.0.0.1", port, token) == 200
    assert int(allow(True)["mobile_drop_url"].split(":")[2].split("/")[0]) == there  # and again


def test_a_name_nobody_knows_holds_nothing_up(server, monkeypatch):
    """Some Macs look for half a minute for the computer's own name when nobody on the network knows it:
    the switch for phones and the search for scanners stood still meanwhile."""
    from pdfmanager import escl, ownname

    monkeypatch.setattr(ownname, "_asking", None)  # (a Mac may still be looking since the test before)
    real, enough, asked = socket.getaddrinfo, threading.Event(), []

    def slow(host, *args, **kwargs):
        if host != socket.gethostname():
            return real(host, *args, **kwargs)
        asked.append(host)
        enough.wait(6)
        raise socket.gaierror(8, "nodename nor servname provided, or not known")

    monkeypatch.setattr(socket, "getaddrinfo", slow)
    port, token = server
    try:
        start = time.monotonic()
        status, data = ask(port, "POST", "/api/companion/allow", b'{"on": true}', **{"X-Pdfm-Token": token})
        assert status == 200 and json.loads(data)["lan_enabled"]
        escl._local_ipv4s()
        assert time.monotonic() - start < 5
        assert len(asked) == 1  # (nobody asks again while the first question is still open)
    finally:
        enough.set()


def test_phones_stay_out_where_the_network_is_turned_off(server, tmp_path, monkeypatch):
    from pdfmanager import policy

    rules = tmp_path / "policy.json"
    rules.write_text(json.dumps({"disable_network": True}))
    monkeypatch.setenv("ZPDF_POLICY_FILE", str(rules))
    policy.clear_cache()
    port, token = server
    try:
        status, data = ask(port, "POST", "/api/companion/allow", b'{"on": true}', **{"X-Pdfm-Token": token})
        assert status == 400 and b"organisation" in data
        info = ask(port, "GET", "/api/companion/info", **{"X-Pdfm-Token": token})[1]
        assert json.loads(info)["lan_enabled"] is False
    finally:
        monkeypatch.undo()
        policy.clear_cache()


def test_a_page_on_a_phone_doesnt_keep_the_app_open(server, app):
    from pdfmanager import gui

    mine = gui._detect_lan_ip()
    if not mine:
        pytest.skip("this computer isn't on a network")
    port, token = server
    seen = json.loads(ask(port, "POST", "/api/companion/allow", b'{"on": true}', **{"X-Pdfm-Token": token})[1])
    there = int(seen["mobile_drop_url"].split(":")[2].split("/")[0])
    conn = http.client.HTTPConnection(mine, there, timeout=10)
    conn.request("GET", "/api/operations", headers={"X-Pdfm-Token": token, "X-Pdfm-Page": "phone"})
    assert conn.getresponse().status == 200
    conn.close()
    assert ask(port, "GET", "/api/operations", **{"X-Pdfm-Token": token, "X-Pdfm-Page": "here"})[0] == 200
    assert list(app.RequestHandlerClass.pages) == ["here"]


def test_the_address_for_phones_is_the_network_in_use(monkeypatch):
    from pdfmanager import gui

    def names(*ips):
        monkeypatch.setattr(gui.socket, "getaddrinfo", lambda *a: [(2, 1, 6, "", (ip, 0)) for ip in ips])

    monkeypatch.setattr(gui, "_routed_ip", lambda: "192.168.1.20")
    names("172.25.32.1", "192.168.1.20")  # a virtual machine's network comes first
    assert gui._detect_lan_ip() == "192.168.1.20"
    names("127.0.1.1")  # (Debian and Ubuntu)
    assert gui._detect_lan_ip() == "192.168.1.20"
    monkeypatch.setattr(gui, "_routed_ip", lambda: None)
    assert gui._detect_lan_ip() is None
