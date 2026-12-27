# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for packaging/follow_release.py: a release without its Mac files gets them."""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("follow_release", ROOT / "packaging" / "follow_release.py")
follow_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(follow_release)

ALL = [f.format(v="3.6.0") for files in follow_release.FILES.values() for f in files]
NO_MAC = {"name": "macos", "conclusion": "cancelled", "runner_name": "", "steps": []}
BROKEN = {"name": "macos", "conclusion": "failure", "runner_name": "GitHub Actions 1", "steps": [{"name": "Build"}]}
STOPPED = {**BROKEN, "conclusion": "cancelled"}  # by a person, while it ran
FINE = {"name": "linux", "conclusion": "success", "runner_name": "GitHub Actions 2", "steps": [{"name": "Build"}]}


class GitHub:
    """Answers as GitHub does, and keeps what it was asked to start."""

    def __init__(self, names, jobs=(), status="completed", runs=True, refuses=False, told=()):
        self.names, self.jobs, self.started, self.refuses = names, list(jobs), [], refuses
        self.told, ended = [{"created_at": when} for when in told], "2026-12-24T11:00:00Z"
        self.runs = [{"id": 5, "status": "completed", "created_at": "2026-12-23T10:00:00Z", "updated_at": ended},
                     {"id": 7, "status": status, "created_at": "2026-12-23T18:00:00Z", "updated_at": ended}] if runs else []

    def __call__(self, path, method="GET", **fields):
        if method == "POST":
            if self.refuses and path.endswith("rerun-failed-jobs"):
                raise RuntimeError("403 this run is over a month old")
            self.started.append((path.split("/actions/")[1], fields))
            return None
        if path.endswith("/releases/latest"):
            return {"tag_name": "v3.6.0", "assets": [{"name": n} for n in self.names]}
        if "/workflows/follow-release.yml/" in path:
            assert "status=failure" in path
            return {"workflow_runs": self.told}
        if "/workflows/" in path:
            assert "branch=v3.6.0" in path
            return {"workflow_runs": self.runs}
        assert "/runs/7/jobs" in path, "the newest build of the release"
        return {"jobs": self.jobs}


def _follow(github, **options):
    return follow_release.follow("o/r", call=github, say=lambda text: None, **options)


WITHOUT_MAC = [n for n in ALL if "macos" not in n]


def test_a_complete_release_is_left_alone():
    github = GitHub(ALL)
    assert _follow(github) == "nothing" and not github.started


def test_no_free_mac_only_that_build_is_asked_for_again():
    github = GitHub(WITHOUT_MAC, [NO_MAC, FINE])
    assert _follow(github, dry_run=True) == "again" and not github.started
    assert _follow(github) == "again" and github.started == [("runs/7/rerun-failed-jobs", {})]


def test_a_run_too_old_to_repeat_is_started_anew():
    github = GitHub(WITHOUT_MAC, [NO_MAC, FINE], refuses=True)
    assert _follow(github) == "new"
    assert github.started == [("workflows/build-app.yml/dispatches", {"ref": "v3.6.0"})]


def test_a_release_whose_build_never_began_gets_one():
    github = GitHub(["ZPDF-3.6.0-windows.zip"], runs=False)
    assert _follow(github) == "new" and len(github.started) == 1


def test_a_running_build_is_waited_for():
    github = GitHub(WITHOUT_MAC, status="in_progress")
    assert _follow(github) == "nothing" and not github.started


@pytest.mark.parametrize("job", [BROKEN, STOPPED, {**BROKEN, "conclusion": "success"}])
def test_a_build_that_went_wrong_is_told_once_and_not_repeated(job):
    github = GitHub(WITHOUT_MAC, [job, FINE])
    assert _follow(github) == "fail" and not github.started
    github = GitHub(WITHOUT_MAC, [job, FINE], told=["2026-12-24T19:40:00Z"])  # (started late, as GitHub does)
    assert _follow(github) == "nothing" and not github.started
    github = GitHub(WITHOUT_MAC, [job, FINE], told=["2026-12-24T09:00:00Z"])  # of another build, before this one ended
    assert _follow(github) == "fail" and not github.started


def test_the_workflow_and_the_build_fit_the_script():
    """The names of the jobs and files are those of the build, and it knows its own workflow."""
    text = (ROOT / ".github" / "workflows" / "build-app.yml").read_text(encoding="utf-8")
    labels = set(re.findall(r"^ +label: (\S+)$", text, re.M)) | {"android-apk"}  # (read as text: not every test machine has a YAML reader)
    assert "\n  android:\n    name: android-apk\n" in text
    assert set(follow_release.FILES) == labels
    for part in ("-windows-standalone.zip", "zpdf_{ver}_*.deb", "ZPDF-{ver}-macos.dmg", "ZPDF-{ver}-{label}.zip"):
        assert part in text
    workflow = (ROOT / ".github" / "workflows" / follow_release.FOLLOW).read_text(encoding="utf-8")
    assert re.findall(r'^    - cron: "\S+ (\S+) \* \* \*"', workflow, re.M) == ["*/3"]
    assert re.search(r"^permissions:\n((?:  .*\n)+)", workflow, re.M)[1].split("#")[0].split() == ["contents:", "read", "actions:", "write"]


def test_update_readme_text():
    import importlib.util

    spec = importlib.util.spec_from_file_location("zpdf_release", ROOT / "packaging" / "release.py")
    assert spec is not None and spec.loader is not None
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)

    sample = (
        "## Latest Release (`v3.4.0`)\n"
        "| **Windows** | [`ZPDF-3.4.0-windows-standalone.zip`]"
        "(https://github.com/Tempura-446/ZPDF-releases/releases/download/v3.4.0/ZPDF-3.4.0-windows-standalone.zip) |\n"
        "| **macOS** | [`ZPDF-3.4.0-macos.dmg`]"
        "(https://github.com/Tempura-446/ZPDF-releases/releases/download/v3.4.0/ZPDF-3.4.0-macos.dmg) |\n"
        "| **Linux** | [`zpdf_3.4.0_amd64.deb`]"
        "(https://github.com/Tempura-446/ZPDF-releases/releases/download/v3.4.0/zpdf_3.4.0_amd64.deb) |\n"
        "| **Android** | [`ZPDF-3.4.0-android.apk`]"
        "(https://github.com/Tempura-446/ZPDF-releases/releases/download/v3.4.0/ZPDF-3.4.0-android.apk) |\n"
        "## Highlights\n- **v3.4.0 — Old highlight**\n"
    )
    out = release.update_readme_text(sample, "3.8.1")
    assert "## Latest Release (`v3.8.1`)" in out
    assert "releases/download/v3.8.1/ZPDF-3.8.1-windows-standalone.zip" in out
    assert "releases/download/v3.8.1/ZPDF-3.8.1-macos.dmg" in out
    assert "releases/download/v3.8.1/zpdf_3.8.1_amd64.deb" in out
    assert "releases/download/v3.8.1/ZPDF-3.8.1-android.apk" in out
    assert "- **v3.4.0 — Old highlight**" in out  # historical highlights untouched
