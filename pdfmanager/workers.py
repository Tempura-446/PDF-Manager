# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Several processes that share the pages of a long file.

A tool gives the work of its pages as methods of a class ("the keeper"), and
a job that asks for them:

    class Reading:
        def __init__(self, path, password): ...
        def read(self, indices): ...          # answers something small
        def settle(self, whole): ...
        def write(self, indices): ...         # with the pages read before
        def close(self): ...

    def job(crew):
        runs = workers.runs(indices, crew.size)
        found = list(crew.map("read", runs, part=(0, 0.9)))
        crew.tell("settle", what_the_whole_document_says(found))
        return list(crew.map("write", runs, same=True, part=(0.9, 1)))

    workers.over(workers.how_many(pages, 0.2), "pdfmanager.x:Reading", (path, password), job)

Each worker makes a keeper of its own and holds on to it, so that pages read
in one step are there for the next (``same``) without being handed over.
Answers come in the order asked, however the work was shared out.

For a short file, or where workers can't be started, the keeper is made and
used right here: there's one way through the code. A worker ends when its
pipe to this program closes, or when this program does. When one dies (out of memory, a page that crashes the PDF engine), the job is done
again by a single one, and after that given up with a plain message: the
program itself goes on.
"""

import contextlib
import importlib
import logging
import multiprocessing
import os
import pickle
import signal
import sys
import tempfile
import threading
import time
import traceback
import types
import zlib
from collections import deque
from multiprocessing.connection import wait

from pdfmanager import progress
from pdfmanager.errors import PdfManagerError

MOST = 8          # more workers than this only wait for the disk and memory
EACH_MB = 450     # memory a worker may need
WORTH = 1.5       # seconds of work that make it worth starting one more worker
AHEAD = 4         # runs per worker that may be done before the one waited for

_log = logging.getLogger("zpdf")


class Lost(Exception):
    """A worker died, or (``started`` is False) none could be started."""

    def __init__(self, why, started=True):
        super().__init__(why)
        self.started = started


class _Remote(Exception):
    """Where in a worker an error came up (shown as its cause)."""


def _cores():
    try:
        return len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        return os.cpu_count() or 1


def _free_mb():
    from pdfmanager.ocr import runner

    return runner._available_memory_mb()


_lock = threading.Lock()
_working = 0  # workers this program has now, of all its jobs


def how_many(pages, seconds):
    """How many workers to use for ``pages`` pages that take about
    ``seconds`` each on one core; 1: none, the work is done here."""
    if multiprocessing.current_process().daemon:
        return 1  # a worker has none of its own
    asked = os.environ.get("PDFM_WORKERS", "")
    if asked.isdigit():
        return max(1, min(int(asked), max(1, pages)))
    n = min(MOST, _cores() - _working, pages, int(pages * seconds / WORTH))
    if n > 1:
        free = _free_mb()
        n = min(n, int(free / EACH_MB)) if free else n
    return max(1, n)


def runs(indices, crew_size, longest=16):
    """``indices`` in runs of neighbours, a run a task: short enough that
    all workers end at about the same time."""
    indices = list(indices)
    size = max(1, min(longest, len(indices) // (max(1, crew_size) * 6)))
    return [indices[k:k + size] for k in range(0, len(indices), size)]


def over(count, keeper, args, job):
    """``job(crew)`` with a crew of ``count`` workers, each with a keeper made
    by ``keeper`` ("module:Class") from ``args``. When a worker dies the job
    is done again from its start, so it must begin what it writes anew."""
    if count > 1:
        for size in (count, 1):
            try:
                with _Crew(size, keeper, args) as crew:
                    return job(crew)
            except Lost as lost:
                _log.warning("workers: %s (%d for %s)", lost, size, keeper)
                if not lost.started:
                    break
        else:
            raise PdfManagerError("this file couldn't be finished: one of its pages stops the program that reads "
                                       "it (Repair may help, or there isn't enough memory)")
    with _Here(keeper, args) as crew:
        return job(crew)


class Shelf:
    """What a keeper holds between two steps, by key. With ``many`` things
    they are packed: a page as it is read takes 5 MB, packed 50 kB."""

    def __init__(self, many):
        self.packed, self.things = many > 40, {}

    def put(self, key, thing):
        self.things[key] = zlib.compress(pickle.dumps(thing, pickle.HIGHEST_PROTOCOL), 1) if self.packed else thing

    def take(self, key):
        thing = self.things.pop(key)
        return pickle.loads(zlib.decompress(thing)) if self.packed else thing  # nosec B301 - put there by put()


def _make(keeper, args):
    module, _, name = keeper.partition(":")
    return getattr(importlib.import_module(module), name)(*args)


def _count(item):
    return len(item) if isinstance(item, (list, tuple)) else 1


class _Here:
    """The keeper used in this process, for a short file."""

    size = 1

    def __init__(self, keeper, args):
        self.keeper = _make(keeper, args)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.keeper.close()

    def tell(self, name, *args):
        getattr(self.keeper, name)(*args)

    def map(self, name, items, same=False, what="page", part=(0.0, 1.0)):
        items = list(items)
        total, done = sum(map(_count, items)), 0
        for item in items:
            _report(done, total, what, part)
            yield getattr(self.keeper, name)(item)
            done += _count(item)


def _report(done, total, what, part):
    start, end = part
    progress.report(done, total, what, fraction_in_part=start + (end - start) * done / max(1, total))


@contextlib.contextmanager
def _without_main():
    """A new process otherwise begins by running this program's main script
    again: slow, and wrong for a script that isn't written for it."""
    main = sys.modules["__main__"]
    sys.modules["__main__"] = types.ModuleType("__main__")
    try:
        yield
    finally:
        sys.modules["__main__"] = main


class _Worker:
    def __init__(self, context, keeper, args):
        self.pipe, theirs = context.Pipe()
        try:
            self.process = context.Process(target=_work, args=(theirs, keeper, args, tempfile.tempdir), daemon=True)
            self.process.start()
        finally:
            theirs.close()
        self.todo = 0       # tasks it has
        self.ready = False  # it has said that its keeper is made


class _Crew:
    def __init__(self, size, keeper, args):
        global _working
        self.size, self.workers, self.where = size, [], {}
        context = multiprocessing.get_context("spawn")
        with _lock:
            _working += size
        try:
            with _lock, _without_main():
                for _ in range(size):
                    self.workers.append(_Worker(context, keeper, args))
        except BaseException as exc:
            self.close()
            if isinstance(exc, (OSError, RuntimeError, ValueError, pickle.PicklingError)):
                raise Lost(f"can't start one: {exc!r}", started=False) from None
            raise

    def __enter__(self):
        return self

    def __exit__(self, kind, exc, trace):
        self.close(kind is not None)

    def close(self, now=True):
        """End the workers: at once, or when they have closed their keepers."""
        global _working
        if self.workers is None:
            return
        for worker in self.workers:
            with contextlib.suppress(OSError):
                worker.pipe.close()
        until = time.monotonic() + (0 if now else 3)
        for worker in self.workers:
            worker.process.join(max(0, until - time.monotonic()))
            if worker.process.is_alive():
                worker.process.terminate()
        for worker in self.workers:
            worker.process.join(3)
            if worker.process.is_alive():
                worker.process.kill()
                worker.process.join(3)
        self.workers = None
        with _lock:
            _working -= self.size

    def _send(self, worker, *message):
        try:
            worker.pipe.send(message)
        except (OSError, ValueError):
            raise self._lost(worker) from None
        worker.todo += 1

    def _lost(self, worker):
        worker.process.join(1)
        return Lost(f"one ended by itself (exit code {worker.process.exitcode})", started=worker.ready)

    def _answers(self):
        """What workers have to say next: [(worker, key, answer)]."""
        while True:
            progress.check()
            by_pipe = {worker.pipe: worker for worker in self.workers}
            heard = []
            for pipe in wait(list(by_pipe), timeout=0.2):
                worker = by_pipe[pipe]
                try:
                    kind, key, value = pipe.recv()
                except (EOFError, OSError):
                    raise self._lost(worker) from None
                if kind == "ready":
                    worker.ready = True
                    continue
                worker.todo -= 1
                if kind == "error":
                    error, where = value
                    raise error from _Remote(where)
                heard.append((worker, key, value))
            if heard:
                return heard

    def tell(self, name, *args):
        """Call ``name`` of every worker's keeper, and wait until all have."""
        for worker in self.workers:
            self._send(worker, None, name, args)
        while any(worker.todo for worker in self.workers):
            self._answers()

    def map(self, name, items, same=False, what="page", part=(0.0, 1.0)):
        """What the keepers' method ``name`` answers for each of ``items``, in
        order. ``same``: each item goes to the worker that had it in the map
        before. ``part``: the part of the job this is, for its progress."""
        items = list(items)
        total, done = sum(map(_count, items)), 0
        waiting = deque(range(len(items)))
        theirs = {worker: deque() for worker in self.workers}
        if same:
            for k in waiting:
                theirs[self.where[k]].append(k)
        else:
            self.where = {}
        answers, following = {}, 0
        _report(0, total, what, part)
        while following < len(items):
            for worker in self.workers:
                while worker.todo < 2:  # one to do, and one to go on with
                    if same:
                        mine = theirs[worker]
                    else:
                        mine = waiting
                    if not mine or mine[0] >= following + AHEAD * self.size + 2:
                        break
                    k = mine.popleft()
                    self.where[k] = worker
                    self._send(worker, k, name, (items[k],))
            for _, k, answer in self._answers():
                answers[k] = answer
                done += _count(items[k])
                _report(done, total, what, part)
            while following in answers:
                yield answers.pop(following)
                following += 1


# -- in a worker -----------------------------------------------------------------------------------------

def _settle(folder):
    """A worker leaves Ctrl+C to the program it works for, ends with it, lets
    other programs go first, and keeps its working files where that one does."""
    tempfile.tempdir = folder
    threading.Thread(target=_end_with, args=(multiprocessing.parent_process(),), daemon=True).start()
    with contextlib.suppress(OSError, ValueError):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        if sys.platform == "win32":
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32")
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            kernel32.SetPriorityClass(ctypes.c_void_p(kernel32.GetCurrentProcess()), 0x4000)  # BELOW_NORMAL
        else:
            os.nice(5)
    except (OSError, AttributeError):
        pass


def _end_with(program):
    program.join()
    os._exit(0)  # in the middle of a page if need be


def _portable(exc):
    """``exc`` if it can be handed over, else one that says the same."""
    try:
        if type(pickle.loads(pickle.dumps(exc))) is type(exc):  # nosec B301 - made here, a line above
            return exc
    except Exception as _exc:
        _log.debug("workers._portable: %s", _exc)
    if isinstance(exc, PdfManagerError):
        return PdfManagerError(str(exc))
    return RuntimeError(f"{type(exc).__name__}: {exc}")


def _work(pipe, keeper, args, folder):
    """A worker's life: make the keeper, do as asked until the pipe closes."""
    _settle(folder)
    code, kept = 0, None
    try:
        key = None
        try:
            kept = _make(keeper, args)
            pipe.send(("ready", None, None))
            while True:
                key, name, given = pipe.recv()
                pipe.send(("answer", key, getattr(kept, name)(*given)))
        except (EOFError, BrokenPipeError, ConnectionResetError):
            pass  # the program this worked for has all it wanted, or is gone
        except MemoryError:
            code = 3  # (as if it had been stopped: tried again with one worker)
        except BaseException as exc:
            code = 1
            with contextlib.suppress(OSError):
                pipe.send(("error", key, (_portable(exc), traceback.format_exc())))
                with contextlib.suppress(EOFError):
                    pipe.recv()  # until it has been heard
        if kept is not None:
            with contextlib.suppress(Exception):
                kept.close()
    finally:
        # Not the usual way out: freeing millions of objects one by one takes seconds.
        os._exit(code)
