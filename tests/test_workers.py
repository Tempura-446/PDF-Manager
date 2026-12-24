# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for the processes that share the pages of a long file."""

import multiprocessing
import os
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import pikepdf
import pytest

from pdfmanager import core, progress, workers

KEEPER = "test_workers:Keeper"


class Keeper:
    """What the workers of these tests do."""

    def __init__(self, folder=None):
        self.folder, self.kept, self.whole = folder and Path(folder), {}, None

    def read(self, indices):
        time.sleep(0.02 if indices[0] % 3 else 0.08)  # they don't end in the order they began
        for i in indices:
            self.kept[i] = os.getpid()
        return [i * i for i in indices]

    def settle(self, whole):
        self.whole = whole

    def write(self, indices):
        return [(i, self.whole, self.kept.pop(i) == os.getpid()) for i in indices]

    def fail(self, index):
        if index == 5:
            raise core.PdfManagerError("page 6 is damaged")
        return index

    def die(self, index):
        """End without a word, the first ``deaths`` times page 5 comes."""
        if index == 5:
            deaths = len(list(self.folder.glob("death*")))
            if deaths < int((self.folder / "limit").read_text()):
                (self.folder / f"death{deaths}").touch()
                os._exit(9)
        return index

    def wait(self, index):
        (self.folder / f"pid{os.getpid()}").touch()
        time.sleep(60)

    def close(self):
        pass


@pytest.fixture(autouse=True)
def nothing_left():
    yield
    assert not multiprocessing.active_children()
    assert workers._working == 0


def _both(crew):
    runs = workers.runs(range(40), crew.size)
    squares = [s for some in crew.map("read", runs) for s in some]
    crew.tell("settle", sum(squares))
    return squares, [w for some in crew.map("write", runs, same=True) for w in some]


@pytest.mark.parametrize("count", [1, 3])
def test_answers_in_order_and_pages_stay_with_their_worker(count):
    squares, written = workers.over(count, KEEPER, (), _both)
    assert squares == [i * i for i in range(40)]
    assert written == [(i, sum(squares), True) for i in range(40)]


@pytest.mark.parametrize("count", [1, 2])
def test_an_error_is_the_one_the_page_gave(count):
    with pytest.raises(core.PdfManagerError, match="page 6 is damaged"):
        workers.over(count, KEEPER, (), lambda crew: list(crew.map("fail", range(20))))


def test_a_worker_that_dies_is_made_up_for(tmp_path):
    (tmp_path / "limit").write_text("1")
    starts = []

    def job(crew):
        starts.append(crew.size)
        return list(crew.map("die", range(12)))

    assert workers.over(3, KEEPER, (str(tmp_path),), job) == list(range(12))
    assert starts == [3, 1]


def test_a_page_that_always_crashes_gives_a_plain_message(tmp_path):
    (tmp_path / "limit").write_text("99")
    with pytest.raises(core.PdfManagerError, match="couldn't be finished"):
        workers.over(2, KEEPER, (str(tmp_path),), lambda crew: list(crew.map("die", range(12))))


def test_without_workers_the_work_is_done_here(monkeypatch):
    def refuse(self):
        raise OSError("no more processes")

    monkeypatch.setattr(multiprocessing.get_context("spawn").Process, "start", refuse)
    assert workers.over(3, KEEPER, (), _both)[0] == [i * i for i in range(40)]


def test_cancel_stops_at_once(tmp_path):
    job = progress.Job()
    job.start(workers.over, 2, KEEPER, (str(tmp_path),), lambda crew: list(crew.map("wait", range(8))))
    until = time.monotonic() + 30
    while len(list(tmp_path.glob("pid*"))) < 2 and time.monotonic() < until:
        time.sleep(0.05)
    assert len(list(tmp_path.glob("pid*"))) == 2
    began = time.monotonic()
    job.cancel()
    job.thread.join(10)
    assert job.state == "cancelled" and time.monotonic() - began < 3


def test_progress_goes_on_over_both_steps():
    seen = []

    def job(crew):
        for _ in crew.map("read", workers.runs(range(40), 2), part=(0, 0.75)):
            seen.append(progress.current().fraction)
        crew.tell("settle", 0)
        for _ in crew.map("write", workers.runs(range(40), 2), same=True, part=(0.75, 1)):
            seen.append(progress.current().fraction)

    task = progress.Job()
    task.run(workers.over, 2, KEEPER, (), job)
    assert task.state == "done" and task.fraction == 1
    assert seen == sorted(seen) and seen[0] < 0.4 and any(0.7 < f <= 0.76 for f in seen)


def test_several_jobs_at_once():
    out = [None] * 3

    def run(k):
        out[k] = workers.over(2, KEEPER, (), _both)[0]

    threads = [threading.Thread(target=run, args=(k,)) for k in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert out == [[i * i for i in range(40)]] * 3


SCRIPT = """
import sys
sys.path[:0] = [{repo!r}, {tests!r}]
print("began", flush=True)
from pdfmanager import workers
print(workers.over(2, "test_workers:Keeper", ({folder!r},), lambda crew: list(crew.map({what!r}, {items!r}))))
"""


def _script(tmp_path, what, items):
    script = tmp_path / "script.py"
    here = Path(__file__).resolve().parent
    script.write_text(SCRIPT.format(repo=str(here.parent), tests=str(here), folder=str(tmp_path), what=what, items=items))
    return [sys.executable, str(script)]


def test_a_script_isnt_run_again_by_each_worker(tmp_path):
    done = subprocess.run(_script(tmp_path, "fail", [1, 2, 3]), capture_output=True, text=True, timeout=60)
    assert done.stdout.split("\n")[:2] == ["began", "[1, 2, 3]"], done.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="uses signals")
def test_workers_end_with_the_program(tmp_path):
    program = subprocess.Popen(_script(tmp_path, "wait", list(range(8))), stdout=subprocess.DEVNULL)
    until = time.monotonic() + 30
    while len(pids := [int(p.name[3:]) for p in tmp_path.glob("pid*")]) < 2 and time.monotonic() < until:
        time.sleep(0.05)
    program.kill()
    program.wait()
    assert len(pids) == 2
    until = time.monotonic() + 10
    while (left := [p for p in pids if _alive(p)]) and time.monotonic() < until:
        time.sleep(0.05)
    for pid in left:
        os.kill(pid, 9)
    assert not left


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        return "Z" not in Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except OSError:
        return sys.platform != "linux"


def test_how_many(monkeypatch):
    monkeypatch.delenv("PDFM_WORKERS", raising=False)
    monkeypatch.setattr(workers, "_cores", lambda: 6)
    monkeypatch.setattr(workers, "_free_mb", lambda: 16000)
    assert workers.how_many(1000, 0.2) == 6
    assert workers.how_many(5, 0.2) == 1, "a short file is done before a worker has started"
    monkeypatch.setattr(workers, "_free_mb", lambda: 1000)
    assert workers.how_many(1000, 0.2) == 2, "no more than there is memory for"
    monkeypatch.setattr(workers, "_free_mb", lambda: None)
    monkeypatch.setattr(workers, "_working", 4)
    assert workers.how_many(1000, 0.2) == 2, "what other jobs of the program leave"
    monkeypatch.setattr(workers, "_working", 0)
    monkeypatch.setenv("PDFM_WORKERS", "3")
    assert workers.how_many(1000, 0.2) == 3 and workers.how_many(2, 0.2) == 2


def test_a_shelf_gives_back_what_it_was_given():
    for many in (3, 1000):
        shelf = workers.Shelf(many)
        shelf.put(1, {"a": [1, 2]})
        assert shelf.take(1) == {"a": [1, 2]}


# -- the tools give the same with workers as without ---------------------------------------------------

@pytest.fixture(scope="module")
def long_pdf(tmp_path_factory):
    """Twelve pages: a heading, text, a ruled table, a running title."""
    from reportlab.pdfgen import canvas

    path = tmp_path_factory.mktemp("long") / "long.pdf"
    c = canvas.Canvas(str(path), pagesize=(400, 500))
    for page in range(1, 13):
        c.setFont("Helvetica", 8)
        c.drawString(40, 480, "The running title")
        c.setFont("Helvetica-Bold", 18)
        c.drawString(40, 440, f"Chapter {page}")
        c.setFont("Helvetica", 11)
        for k in range(4):
            c.drawString(40, 415 - k * 14, f"Line {k} of page {page}, which says something of its own.")
        for x in (40, 140, 240):
            c.line(x, 300, x, 340)
        for y in (300, 320, 340):
            c.line(40, y, 240, y)
        for k, word in enumerate(("Name", "Sum", f"Part {page}", str(page * 7))):
            c.drawString(46 + 100 * (k % 2), 326 - 20 * (k // 2), word)
        c.showPage()
    c.save()
    return path


def _result(tool, path, folder):
    from pdfmanager import cbz, compare, core, outline, redline, tables

    if tool == "tables":
        return tables.find_tables(path)
    if tool == "clauses":
        return redline.extract_clauses(path)
    if tool == "headings":
        return outline.detect_headings(path)
    if tool == "compare":
        core.rotate(path, folder / "turned.pdf", 180, "3")
        return compare.compare_summary(path, folder / "turned.pdf")
    if tool == "images":
        return [(p.name, p.read_bytes()) for p in core.pdf_to_images(path, folder / "pictures", dpi=50, pages="2-12")]
    if tool == "cbz":
        cbz.pdf_to_cbz(path, folder / "book.cbz", dpi=50)
        with zipfile.ZipFile(folder / "book.cbz") as made:
            return [(name, made.read(name)) for name in made.namelist()]
    if tool == "looks":
        from pdfmanager import looks

        with pikepdf.open(path) as pdf:
            for number in (2, 9):  # two pages lose what is on them
                pdf.pages[number].Contents = pdf.make_stream(b"")
            pdf.save(folder / "spoilt.pdf")
        assert looks.Before(path).changed(path) == []
        return (looks.Before(path).changed(folder / "spoilt.pdf"), looks.changed_pages(path, folder / "spoilt.pdf"),
                looks.changed_pages(folder / "spoilt.pdf", path, lost_only=True))
    if tool == "tag":
        from pdfmanager import accessibility

        accessibility.autotag(path, folder / "tagged.pdf")
        with pikepdf.open(folder / "tagged.pdf") as pdf:
            return [page.Contents.read_bytes() for page in pdf.pages], [
                str(o.get("/S")) for o in pdf.objects if isinstance(o, pikepdf.Dictionary) and "/S" in o]
    raise ValueError(tool)


@pytest.mark.parametrize("tool", ["tables", "clauses", "headings", "compare", "images", "cbz", "tag", "looks"])
def test_a_tool_gives_the_same_with_workers(tool, long_pdf, tmp_path, monkeypatch):
    results = []
    for count in ("1", "2"):
        monkeypatch.setenv("PDFM_WORKERS", count)
        (tmp_path / count).mkdir()
        results.append(_result(tool, long_pdf, tmp_path / count))
    assert results[0] and results[0] == results[1]
