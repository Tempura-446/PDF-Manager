# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The browser's helper for the app's own files (sw.js): an updated app runs its new code at once."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WORKER = Path(__file__).resolve().parent.parent / "pdfmanager" / "static" / "sw.js"

# sw.js with a stand-in for the browser: what it answers for an address, with
# the app running (``app``: its files) or not, and the copies kept from before.
DRIVE = """
const vm = require("vm"), fs = require("fs");
const kept = new Map([["/static/reader.js", "old"]]); let app = { "/static/reader.js": "new" };
class Res { constructor(body, ok = true) { this.body = body; this.ok = ok; } clone() { return new Res(this.body, this.ok); } static error() { return new Res("failed", false); } }
const path = (r) => new URL(r.url).pathname, on = {};
const cache = { match: async (r) => kept.has(path(r)) ? new Res(kept.get(path(r))) : undefined, put: async (r, res) => { kept.set(path(r), res.body); } };
const self = { addEventListener: (name, fn) => { on[name] = fn; }, location: { origin: "http://127.0.0.1:1" } };
vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), { self, URL, Response: Res, Promise,
  caches: { open: async () => cache, match: cache.match, keys: async () => [] },
  fetch: async (r) => { if (!app) throw new TypeError("can't be reached"); return path(r) in app ? new Res(app[path(r)]) : new Res("none", false); } });
const ask = async (p) => { let answer = null; const later = [];
  on.fetch({ request: { method: "GET", url: "http://127.0.0.1:1" + p }, respondWith: (a) => { answer = a; }, waitUntil: (w) => later.push(w) });
  const res = answer && await answer; await Promise.all(later); return res ? res.body : "left alone"; };
(async () => { const out = { updated: await ask("/static/reader.js"), document: await ask("/api/open") };
  app = null; out.offline = await ask("/static/reader.js"); out.unknown = await ask("/static/other.js"); console.log(JSON.stringify(out)); })();
"""


def test_the_new_file_first_and_the_kept_one_only_without_the_app():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    run = subprocess.run([node, "-e", DRIVE, str(WORKER)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == {"updated": "new", "document": "left alone", "offline": "new", "unknown": "failed"}
