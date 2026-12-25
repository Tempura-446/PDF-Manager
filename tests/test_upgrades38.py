# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The interface upgrades of 3.8.0 (upgrades38.js drives the app in a headless Chromium)."""

import json
import os
import re
import shutil
import subprocess
import threading
from html.parser import HTMLParser
from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

from pdfmanager import appdata, gui
from test_redact_places import everywhere

HERE = Path(__file__).parent


def a_pdf(path, pages):
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    c.setTitle(path.stem)
    for n in range(pages):
        c.setFont("Helvetica", 18)
        c.drawString(72, 700, f"Page {n + 1} of the report")
        c.showPage()
    c.save()
    return path


@pytest.fixture(scope="module")
def seen(tmp_path_factory):
    folder = tmp_path_factory.mktemp("upgrades")
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True, cwd=folder).returncode:
        pytest.skip("needs Node.js with Playwright")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(appdata, "data_dir", lambda: folder / "appdata")
        srv, url = gui.make_server()
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            opened = srv.RequestHandlerClass.opened
            cfg = {name: opened.add(a_pdf(folder / f"{name}.pdf", 5)) for name in ("report", "menu", "calm", "twice")}
            clean = everywhere(folder / "clean.pdf")
            cfg |= {"clean": opened.add(clean), "cleanPath": str(clean)}
            shelf = folder / "shelf"
            shelf.mkdir()
            for name, title, author in (("mdick_v2_final", "Moby Dick; or, The Whale", "Herman Melville"), ("scan0001", "untitled", "(anonymous)"),
                                        ("report-17", "Microsoft Word - rep17.docx", "Unknown")):
                c = canvas.Canvas(str(shelf / f"{name}.pdf"))
                c.setTitle(title)
                c.setAuthor(author)
                for n in range(3):
                    c.drawString(72, 700, f"Call me page {n + 1} of the whale")
                    c.showPage()
                c.save()
            cfg["shelf"] = str(shelf)
            cfg |= {"three": [opened.add(a_pdf(folder / f"{name}.pdf", 2)) for name in ("One", "Two", "Three")], "shots": os.environ.get("ZPDF_SHOTS"),
                   "only": os.environ.get("ZPDF_ONLY")}
            run = subprocess.run([node, str(HERE / "upgrades38.js"), url, json.dumps(cfg)],
                                 capture_output=True, text=True, encoding="utf-8", cwd=folder, timeout=240)
        finally:
            srv.shutdown()
            srv.server_close()
    assert run.returncode == 0, run.stderr
    found = json.loads(run.stdout.strip().splitlines()[-1])
    assert found["errors"] == [], "\n".join(found["errors"])
    return found


def test_edit_has_its_own_button(seen):
    edit = seen["edit"]
    tools = ["Edit text", "Edit pictures", "Links", "Redact"]
    first = edit["edit"]
    assert first["shown"] and first["name"] == "Edit" and first["mode"] == "EDITTEXT" and first["pressed"] == ["Edit"], first
    assert first["tools"][1:] == tools and first["lines"] == 1, first
    assert edit["opened"], "a click on a line opens it to change"
    marks = edit["annotate"]
    assert marks["name"] == "Annotate" and marks["mode"] == "NONE" and marks["pressed"] == ["Annotate & sign"], marks
    assert "Highlight" in marks["tools"] and not set(tools) & set(marks["tools"]), marks
    assert edit["draw"]["mode"] == "INK"
    assert edit["back"]["mode"] == "EDITTEXT" and edit["back"]["pressed"] == ["Edit"], "Draw is put away"
    assert edit["escape"]["shown"] and edit["escape"]["mode"] == "NONE" and edit["escape"]["name"] == "Edit"
    assert not edit["closed"]["shown"] and edit["closed"]["pressed"] == [] and edit["closed"]["focus"] == "Edit"
    assert edit["redact"]["name"] == "Edit" and edit["redact"]["mode"] == "REDACT"
    assert edit["afterFind"] == edit["redact"]
    assert not {width: over for width, over in edit["fits"].items() if any(over)}


def test_more_menu_is_short_and_grouped(seen):
    menu = seen["menu"]
    top = menu["top"]
    assert top["rows"] == ["Open a PDF…", "Save", "Save as…", "Print…", "Document properties", "Close this document",
                           "View", "Pages and forms", "Check and compare", "Read and translate", "Export",
                           "Workspace sessions…", "All tools and commands…"], top
    assert top["open"] and top["focus"] == "Open a PDF…" and top["scrolls"] <= 0, top
    assert menu["icons"], "every row and command has its icon"
    for name, part in menu["parts"].items():
        assert part["part"] == name and part["rows"][0] == name and part["expanded"] == [name], part
        assert 5 <= len(part["rows"]) <= 14 and part["scrolls"] <= 0 and part["focus"] == part["rows"][1], part
    assert menu["back"]["part"] == "" and menu["back"]["focus"] == "Export" and menu["back"]["expanded"] == []
    assert menu["into"]["part"] == "View" and menu["into"]["focus"] == "Cover page alone", menu["into"]
    assert menu["out"]["open"] and menu["out"]["part"] == "" and menu["out"]["focus"] == "View", menu["out"]
    assert not menu["closed"]["open"] and menu["closed"]["focus"] == "More", menu["closed"]
    assert menu["dark"] == "night" and menu["darkOn"] == "true"
    assert all(menu["small"].values()), menu["small"]


def test_keys_open_switch_and_close(seen):
    keys = seen["keys"]
    assert keys["start"] and keys["tool"], keys
    assert keys["at"] == "Three.pdf" and keys["next"] == "One.pdf" and keys["twice"] == "Three.pdf", keys
    assert keys["before"] == "Two.pdf" and keys["page"] == ["Three.pdf", "Two.pdf"], keys
    assert keys["saved"] == {"dirty": False, "saved": 1}, keys["saved"]
    assert "Two" in keys["asked"] and keys["empty"], keys


def test_opening_a_bar_moves_nothing(seen):
    wide, narrow = seen["calm"]["1280"], seen["calm"]["1130"]
    assert wide["start"]["side"], wide
    assert all(step == wide["start"] for step in wide.values()), wide
    assert narrow["start"]["side"] and narrow["closed"] == narrow["start"], narrow
    assert not any(narrow[step]["side"] for step in ("edit", "annotate", "find")), narrow


def test_clean_those_too(seen):
    clean = seen["clean"]
    asked = clean["asked"]
    assert asked["title"] == "“Jane Doe” is still in the file" and asked["buttons"] == ["Leave them", "Clean those too"], asked
    assert len(asked["places"]) == 6 and asked["places"][0].startswith("The document's details (") and "A link on page 2" in asked["places"], asked
    assert "Also removed, because it says it: the attached file letter.txt." in clean["done"] and clean["title"] == "Contract with ███", clean
    assert "“of the report” can still be read on pages 2, 3, 4, 5." in clean["others"] and clean["marked"] == "Black out 4 areas", clean
    assert "Also taken out of" in clean["tool"] and "Checked: nothing redacted is left" in clean["tool"] and clean["offered"] == 0, clean


def test_settings_count_at_once(seen):
    s = seen["settings"]
    assert s["buttons"] == ["Close"] and s["hint"] == "Changes are saved as you make them.", s
    assert s["quality"] == "fast" and s["atStart"], s
    assert s["refused"] == [True, True] and s["keptUrl"] != "ftp://nowhere", s
    assert s["kept"] == ["llm", "http://localhost:9999/v1", "my-model", True, "Haus = home"], s
    assert s["check"] == ["Check for updates now", "Updates"] and s["answer"] == "You have the newest version (9.9.9).", s


def test_large_screens_are_used(seen):
    for width in ("2560", "1920", "1366"):
        at, middle = seen["wide"][width], (int(width) - 64) / 2 + 64
        for name in ("watermark", "redact"):
            page = at[name]
            files, options = page["files"], page["options"]
            assert options[0] >= files[2] + 12 and options[1] == files[1], f"the options stand beside the files at {width}: {page}"
            assert abs((files[0] + options[2]) / 2 - middle) <= 8, f"in the middle at {width}: {page}"
            assert options[2] - files[0] >= min(1400, int(width) - 64 - 120), page
            assert abs(page["run"][2] - options[2]) <= 2 and abs(page["find"][2] - options[2]) <= 2 and abs(page["name"][0] - files[0]) <= 2, f"one line on each side: {page}"
            assert page["over"] <= 0, page
        assert at["watermark"]["under"] == 0, "no field runs under the preview"
        assert at["redact"]["panel"][2] == at["redact"]["files"][2]
        start = at["start"]["start"]
        assert start[2] - start[0] >= min(1400, int(width) - 64 - 120) and abs((start[0] + start[2]) / 2 - middle) <= 8, start
        assert at["folder"]["files"] is None and at["folder"]["options"][0] == at["folder"]["name"][0], at["folder"]
    at = seen["wide"]["1280"]["watermark"]
    assert at["options"][1] > at["files"][3] and at["under"] == 0 and at["over"] <= 0, f"smaller windows as before: {at}"


def test_the_bookshelf_names_books_and_works_by_keyboard(seen):
    s = seen["shelf"]
    assert s["cards"] == {"Moby Dick; or, The Whale": "Herman Melville", "scan0001": "", "report-17": ""}, s["cards"]
    assert s["inside"] == 0 and s["blank"] >= 24, s
    title = "Moby Dick; or, The Whale"
    assert s["names"] == [title, f"Add tags: {title}", f"Favorite: {title}", f"Details and export: {title}"], s["names"]
    assert [c.split()[0] for c in s["stops"]] == ["shelf-tag-edit", "shelf-fav-btn", "shelf-info-btn"], s["stops"]
    assert s["favorite"] == [f"Favorite: {title}", "true"] and s["details"] == title, s
    assert s["heading"] == ["mdick_v2_final.pdf"], s["heading"]
    assert s["filter"] == [["Finished", "true", 0], ["Finished", "false", 3]], s["filter"]
    assert s["goingOn"] == title and s["found"] == title, s
    for theme, pairs in s["muted"].items():
        for ink, paper in pairs:
            assert contrast(ink, paper) >= 4.5, f"{theme}: {ink} on {paper}"


@pytest.mark.parametrize("title, shown", [
    ("untitled", None), ("(anonymous)", None), ("Untitled Document 3", None), ("Microsoft Word - offer.docx", None), ("offer_final.indd", None), ("  ", None), (None, None),
    ("Document2", None), ("Presentation", None), ("The Unknown Soldier", "The Unknown Soldier"), ("Anonymous Lawyer", "Anonymous Lawyer"), ("1984", "1984"),
    ("Documentary Film", "Documentary Film"), ("Using  Node.js\nin Practice", "Using Node.js in Practice"), ("百年孤独", "百年孤独")])
def test_a_title_nobody_gave_is_no_title(title, shown):
    from pdfmanager import ebooks

    assert ebooks.real_title(title, "file") == (shown or "file")


def contrast(a, b):
    def light(rgb):
        parts = [c / 255 / 12.92 if c / 255 <= 0.03928 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    dark, bright = sorted((light(a), light(b)))
    return (bright + 0.05) / (dark + 0.05)


def test_the_main_button_is_the_same_red_everywhere(seen):
    for scheme, red in (("light", [212, 56, 44]), ("dark", [239, 90, 76])):
        at = seen["colour"][scheme]
        assert [b["name"] for b in at["start"]] == ["Open a file"], at["start"]
        assert at["settings"] == [], "Settings count at once, so nothing there is the main button"
        assert len(at["tool"]) == 1, at["tool"]
        assert [b["name"] for b in at["window"]] == ["Save"], at["window"]
        assert at["onlyClose"] == [], "a window that only closes has no main button"
        assert "Open a PDF" in [b["name"] for b in at["reader"]], at["reader"]
        for button in sum((at[screen] for screen in ("start", "settings", "tool", "window", "reader")), []):
            assert button["fill"] == red and contrast(button["fill"], button["ink"]) >= 4.5, (scheme, button)


# What the programs inside ZPDF are called says nothing to the people using it. (The list of extra models gives
# the model's own name, in brackets after what it's for.)
INSIDE = re.compile(r"Turbo|PDFium|C\+\+|ONNX|DirectML|FTS5|SQLite|\bRAM\b|\bLLMs?\b|\bLAN\b|SHA-256|MADLAD|PP-OCR|inpaint|neural|Kokoro|Baberu|\bLaMa\b|endpoint", re.I)


def test_manga_lens_can_always_be_closed(seen):
    lens = seen["lens"]
    assert lens["1280"]["bar"]["bottom"] - lens["1280"]["bar"]["top"] < 56, "one line"
    for width in ("1280", "700", "380"):
        assert (lens[width]["dock"] is None) == (width == "1280"), "a narrow window has page buttons at the bottom"
        assert lens[width]["dock"] is None or lens[width]["bar"]["bottom"] <= lens[width]["dock"], "they don't cover Manga Lens"
        bar, close = lens[width]["bar"], lens[width]["close"]
        assert not lens[width]["hit"], "nothing is under Close"
        assert 0 <= close["top"] - bar["top"] < 16 and 0 <= bar["right"] - close["right"] < 16
        assert bar["left"] >= 0 and bar["right"] <= int(width)
    assert lens["1280"]["bar"]["left"] > 64, "the buttons at the left stay free"
    assert lens["closed"]


def test_the_page_for_phones(seen):
    phone = seen["phone"]
    assert phone["before"] is False, "nothing to send yet"
    assert phone["one"] == ["Take another photo", "Send this page to the computer"]
    assert phone["three"] == "Send 3 pages to the computer"
    assert phone["small"] == [] and phone["wide"] <= 0
    assert phone["sent"] == ["It's open on your computer now.", False, "Take a photo"]
    assert phone["away"] == "The computer can't be reached. Is ZPDF open there, and is this phone on the same Wi-Fi?"
    assert "Connect Phone" in phone["noKey"]


def test_the_words_are_everyday_ones():
    from pdfmanager import models_manager, privacy
    from pdfmanager.server.operations import catalog

    class Words(HTMLParser):
        def __init__(self):
            super().__init__()
            self.said, self.skip = [], 0

        def handle_starttag(self, tag, attrs):
            self.skip += tag in ("script", "style")
            self.said += [v for k, v in attrs if k in ("title", "placeholder", "aria-label") and v]

        def handle_endtag(self, tag):
            self.skip -= tag in ("script", "style")

        def handle_data(self, data):
            if not self.skip:
                self.said.append(data)

    package = Path(gui.__file__).parent
    page = Words()
    page.feed((package / "gui.html").read_text(encoding="utf-8"))
    page.feed((package / "static" / "mobile-drop.html").read_text(encoding="utf-8"))

    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for key, part in value.items():
                if key in ("label", "help", "hint", "placeholder", "action", "choices", "fields", "what", "when", "sends"):
                    yield from strings(part)
        elif isinstance(value, (list, tuple)):
            for part in value:
                yield from strings(part)

    said = page.said + list(strings(catalog.OPERATIONS)) + list(strings(privacy.ONLINE))
    said += [pack["name"] for pack in models_manager._PACK_DEFS] + [re.sub(r" \([^)]*\)$", "", pack["description"]) for pack in models_manager._PACK_DEFS]
    for file in (package / "locales").glob("*.json"):
        said += [str(v) for v in json.loads(file.read_text(encoding="utf-8")).values()]
    # Texts in the scripts: what's in quotes and reads like a sentence or a name.
    for file in [*(package / "static").glob("*.js"), package / "static" / "mobile-drop.html"]:
        for line in file.read_text(encoding="utf-8").splitlines():
            if not line.lstrip().startswith(("//", "*", "/*", "import ", "export ")):
                said += [m for m in re.findall(r"""["`]([A-Z][^"`]* [^"`]*)["`]""", line)]
    assert len(said) > 1500
    left = [text for text in said if INSIDE.search(re.sub(r"\$\{[^}]*\}", "", text))]
    assert not left, "\n".join(left)
