# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Sees to it that the newest release has its files for every system.

GitHub cancels a job that gets no machine within a quarter of an hour, which
happens to the Mac build when many want a Mac. The release is then out
without its Mac files. ``.github/workflows/follow-release.yml`` runs this
every few hours: files missing because a job got no machine are asked for
again, from the same build run, so only that job is repeated. A build that
failed by itself isn't tried again, as it would fail the same way: this ends
with an error, for which GitHub sends the owner a mail, and is quiet about it
from then on.

    python packaging/follow_release.py [--dry-run]

It uses the ``gh`` program and its token (``GH_TOKEN``, allowed to start
workflows of this repository).
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

RELEASES = "Tempura-446/ZPDF-releases"
BUILD = "build-app.yml"
FOLLOW = "follow-release.yml"  # the workflow that runs this
# The job that makes a system's files, and those files.
FILES = {
    "windows": ("ZPDF-{v}-windows-standalone.zip",),
    "linux": ("ZPDF-{v}-linux.zip", "zpdf_{v}_amd64.deb"),
    "macos": ("ZPDF-{v}-macos.dmg", "ZPDF-{v}-macos.zip"),
    "android-apk": ("ZPDF-{v}-android.apk",),
}


def gh(path, method="GET", **fields):
    """An answer of GitHub's API, or None when it gives none (a request that starts something)."""
    command = ["gh", "api", "-X", method, path]
    for key, value in fields.items():
        command += ["-f", f"{key}={value}"]
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise RuntimeError(f"{method} {path}: {(done.stderr or done.stdout).strip()}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def missing(version, names):
    """{job: its files that aren't in the release}, only jobs with any."""
    lacks = {job: [f.format(v=version) for f in files if f.format(v=version) not in names]
             for job, files in FILES.items()}
    return {job: files for job, files in lacks.items() if files}


def no_machine(job):
    """Whether GitHub gave up on a job before any machine took it."""
    return job["conclusion"] == "cancelled" and not job.get("runner_name") and not job.get("steps")


def _when(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def decide(lacks, run, jobs, errors=()):
    """(what to do, why): "nothing", "again" (the jobs of the run that didn't
    get through), "new" (a run of its own) or "fail" (someone has to look).
    ``errors``: the runs of this that ended with an error. One since the
    build ended has told of it. (Not by the clock: GitHub starts runs late,
    and leaves some out.)"""
    if not lacks:
        return "nothing", "every file is there"
    files = ", ".join(f for names in lacks.values() for f in names)
    if run is None:
        return "new", f"{files} missing, and no build was started"
    if run["status"] != "completed":
        return "nothing", f"{files} missing, but the build is still running"
    mine = {job["name"]: job for job in jobs}
    broken = [name for name in lacks if name not in mine or not no_machine(mine[name])]
    if len(broken) < len(lacks):  # asking again repeats the broken ones too, which does no harm
        return "again", f"{files} missing: there was no free machine"
    if any(_when(error["created_at"]) > _when(run["updated_at"]) for error in errors):
        return "nothing", f"{files} missing: the build of {', '.join(broken)} went wrong (already told)"
    return "fail", f"{files} missing: the build of {', '.join(broken)} went wrong, see {run.get('html_url', '')}"


def follow(repo, call=gh, dry_run=False, say=print):
    """Looks at the newest release and starts what is needed; returns what ``decide`` said."""
    release = call(f"repos/{RELEASES}/releases/latest")
    tag = release["tag_name"]
    lacks = missing(tag.lstrip("v"), {a["name"] for a in release["assets"]})
    run, jobs, errors = None, [], []
    if lacks:
        runs = call(f"repos/{repo}/actions/workflows/{BUILD}/runs?branch={tag}&per_page=20")["workflow_runs"]
        run = max(runs, key=lambda r: r["created_at"], default=None)
        if run and run["status"] == "completed":
            jobs = call(f"repos/{repo}/actions/runs/{run['id']}/jobs?filter=latest&per_page=50")["jobs"]
            errors = call(f"repos/{repo}/actions/workflows/{FOLLOW}/runs?status=failure&per_page=20")["workflow_runs"]
    todo, why = decide(lacks, run, jobs, errors)
    say(f"{tag}: {why}")
    if dry_run:
        return todo
    if todo == "again":
        try:
            call(f"repos/{repo}/actions/runs/{run['id']}/rerun-failed-jobs", "POST")
            say("asked for the build again")
        except RuntimeError as exc:  # too old, or repeated too often
            say(f"{exc}; starting a new build instead")
            todo = "new"
    if todo == "new":
        call(f"repos/{repo}/actions/workflows/{BUILD}/dispatches", "POST", ref=tag)
        say("started a new build")
    return todo


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="only say what would be done")
    args = parser.parse_args()
    return follow(os.environ.get("GITHUB_REPOSITORY", "Tempura-446/PDF-Manager"), dry_run=args.dry_run) == "fail"


if __name__ == "__main__":
    sys.exit(main())
