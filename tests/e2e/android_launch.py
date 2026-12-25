# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Start the built Android app on an emulated phone, as a person would.

    python tests/e2e/android_launch.py --apk dist/ZPDF-3.6.0-android.apk

The app that people install is shrunk by R8, which removes what it takes for
unused; unit tests and debug builds never see that app. So this installs the
very file that is published, opens it, opens a PDF in it, and lets ML Kit
(OCR, QR codes, scanning) make its parts, and fails when the app ends or
something in it is missing.

Without a phone attached it makes one (the Android SDK in ANDROID_HOME;
quick where /dev/kvm can be used, a quarter of an hour where it can't).
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

APP = "com.tempura446.zpdf"
TEXTS = Path(__file__).resolve().parents[2] / "mobile" / "android" / "app" / "src" / "main" / "res" / "values" / "strings.xml"
# What is pressed, by the names the app's own texts have: a new wording needs no change here.
PRESSED = ("reader_settings", "page_text", "back_to_library", "computer", "scan_code")
IMAGE = "system-images;android-34;google_apis;x86_64"
# The word on the test page, in strokes on a grid: a page without text, like a scan.
WORD = "HELLO"
STROKES = {
    "H": [[(0, 0), (0, 6)], [(4, 0), (4, 6)], [(0, 3), (4, 3)]],
    "E": [[(4, 0), (0, 0), (0, 6), (4, 6)], [(0, 3), (3, 3)]],
    "L": [[(0, 6), (0, 0), (4, 0)]],
    "O": [[(1.3, 0), (2.7, 0), (4, 1.5), (4, 4.5), (2.7, 6), (1.3, 6), (0, 4.5), (0, 1.5), (1.3, 0)]],
}


def app_texts():
    """The words on the app's buttons: {name in PRESSED: text}."""
    texts = {node.get("name"): node.text or "" for node in ET.parse(TEXTS).getroot().iter("string")}
    return {name: texts[name].replace("\\'", "'") for name in PRESSED}


def drawn_page():
    """A PDF with one page that shows WORD."""
    ops = ["5 w 1 J 1 j"]
    for k, letter in enumerate(WORD):
        for line in STROKES[letter]:
            points = [f"{45 + k * 44 + x * 7:.1f} {280 + y * 7:.1f}" for x, y in line]
            ops.append(f"{points[0]} m " + " ".join(f"{p} l" for p in points[1:]) + " S")
    drawing = "\n".join(ops)
    return ("%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            "2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            "3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 400]/Contents 4 0 R/Resources<<>>>>endobj\n"
            f"4 0 obj<</Length {len(drawing)}>>stream\n{drawing}\nendstream endobj\n"
            "trailer<</Root 1 0 R>>\n").encode()


class Phone:
    def __init__(self, adb, serial=None, slow=1.0):
        self.adb, self.serial, self.slow = [str(adb)] + (["-s", serial] if serial else []), serial, slow

    def run(self, *args, timeout=60, check=True):
        done = subprocess.run([*self.adb, *args], capture_output=True, text=True, errors="replace",
                              timeout=timeout * self.slow, stdin=subprocess.DEVNULL)
        if check and done.returncode:
            raise RuntimeError(f"adb {' '.join(args)[:120]}: {done.stdout[-800:]} {done.stderr[-800:]}")
        return done.stdout

    def shell(self, command, timeout=60, check=True):
        return self.run("shell", command, timeout=timeout, check=check).strip()

    def wait(self, what, test, seconds):
        until = time.monotonic() + seconds * self.slow
        while time.monotonic() < until:
            try:
                found = test()
            except (RuntimeError, subprocess.TimeoutExpired):
                found = None
            if found:
                return found
            time.sleep(1)
        raise AssertionError(f"waited {seconds * self.slow:.0f} s in vain: {what}")

    def labels(self):
        """What is on the screen: (text or description, x, y)."""
        self.shell("uiautomator dump /sdcard/zpdf-screen.xml", timeout=60)
        found = []
        for node in re.findall(r"<node [^>]*>", self.shell("cat /sdcard/zpdf-screen.xml")):
            value = {key: (re.search(rf' {key}="([^"]*)"', node) or ("", ""))[1]
                     for key in ("text", "content-desc", "bounds")}
            box = [int(n) for n in re.findall(r"\d+", value["bounds"])]
            label = value["text"] or value["content-desc"]
            if label and len(box) == 4:
                found.append((label, (box[0] + box[2]) // 2, (box[1] + box[3]) // 2))
        return found

    def see(self, what, seconds=30, scroll=False):
        """The shortest label with ``what`` in it, once it shows; ``scroll`` looks further down for it."""
        seen = []

        def there():
            self.fail_on_crash(what)
            seen[:] = self.labels()
            for label in seen:  # (a slow phone's own message, in the way of the app)
                if label[0] == "Wait" and any("responding" in other[0] for other in seen):
                    self.shell(f"input tap {label[1]} {label[2]}")
                    return None
            fits = [label for label in seen if what.lower() in label[0].lower()]
            if scroll and seen and not fits:
                self.shell(f"input swipe {self.middle} {self.height * 4 // 5} {self.middle} {self.height * 2 // 5} 400")
            return min(fits, key=lambda label: len(label[0]), default=None)  # the button, not a text about it

        try:
            return self.wait(f"{what!r} on the screen", there, seconds)
        except AssertionError as exc:
            raise SystemExit(f"FAILED: {exc}; there is only {[label[0] for label in seen]}")

    def tap(self, what, scroll=False):
        label, x, y = self.see(what, scroll=scroll)
        self.shell(f"input tap {x} {y}")
        print(f"ok: pressed {label!r}", flush=True)

    # -- the app --

    def fail_on_crash(self, during):
        if crash := self.crash():
            raise SystemExit(f"FAILED: the app ended or is incomplete ({during}):\n{crash}")

    def crash(self):
        """What the log says of the app ending, or of parts of it missing."""
        log = self.run("logcat", "-d", "-b", "main,crash", timeout=60)
        lines = log.splitlines()
        for k, line in enumerate(lines):
            if "FATAL EXCEPTION" in line and any(APP in ln for ln in lines[k:k + 4]):
                return "\n".join(lines[k:k + 40])
            if re.search(r"Invalid component registrar|ML Kit could not start", line):
                return "\n".join(lines[k:k + 12])
        return ""

    def on_screen(self, activity):
        shown = self.shell("dumpsys activity activities | grep -E 'ResumedActivity'", check=False)
        return f"{APP}/.{activity}" in shown or f"{APP}/{APP}.{activity}" in shown

    def expect(self, activity, seconds=30):
        """``activity`` is on the screen, and the app is still there a while later."""
        def there():
            self.fail_on_crash(activity)
            return self.on_screen(activity)

        try:
            self.wait(f"{activity} on the screen", there, seconds)
            time.sleep(3 * self.slow)
            there()
            assert self.shell(f"pidof {APP}", check=False), "the app isn't running"
        except AssertionError as exc:
            log = self.run("logcat", "-d", "-t", "300", check=False)
            raise SystemExit(f"FAILED: {exc}\n{self.shell('dumpsys activity activities | head -40', check=False)}\n{log}")
        print(f"ok: {activity}", flush=True)

    def picture(self, path):
        with open(path, "wb") as out:
            subprocess.run([*self.adb, "exec-out", "screencap", "-p"], stdout=out, timeout=60 * self.slow, check=False)


def boot(sdk, image, folder, slow):
    """Make a phone and start it: (its process, Phone)."""
    tools = next(iter(sorted((sdk / "cmdline-tools").glob("*/bin"), reverse=True)))
    subprocess.run([str(tools / "sdkmanager"), f"--sdk_root={sdk}", "emulator", "platform-tools", image],
                   input="y\n" * 20, text=True, check=True, stdout=subprocess.DEVNULL)
    env = dict(os.environ, ANDROID_HOME=str(sdk), ANDROID_SDK_ROOT=str(sdk), ANDROID_AVD_HOME=str(folder))
    subprocess.run([str(tools / "avdmanager"), "create", "avd", "-n", "zpdf", "-k", image, "-p", str(folder / "zpdf.avd"),
                    "--force"], input="no\n", text=True, check=True, env=env, stdout=subprocess.DEVNULL)
    process = subprocess.Popen(
        [str(sdk / "emulator" / "emulator"), "-avd", "zpdf", "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot",
         "-gpu", "swiftshader_indirect", "-camera-back", "emulated", "-memory", "3072"], env=env,
        stdout=open(folder / "emulator.log", "wb"), stderr=subprocess.STDOUT)
    phone = Phone(sdk / "platform-tools" / "adb", "emulator-5554", slow)

    def up():
        if process.poll() is not None:
            raise SystemExit("the emulator ended:\n" + (folder / "emulator.log").read_text(errors="replace")[-3000:])
        return phone.shell("getprop sys.boot_completed", timeout=10) == "1" and "package:" in phone.shell("pm path android")

    phone.wait("the phone's start", up, 300)
    return process, phone


def check(phone, apk, pictures=None):
    texts = app_texts()
    phone.shell(f"pm uninstall {APP}", check=False)
    phone.run("install", "-r", "-g", str(apk), timeout=300)
    print("ok: installed", flush=True)
    phone.run("logcat", "-c")
    phone.middle, phone.height = (int(n) for n in re.findall(r"(\d+)x(\d+)", phone.shell("wm size"))[-1])
    phone.middle //= 2

    def shot(name):
        if pictures:
            pictures.mkdir(parents=True, exist_ok=True)
            phone.picture(pictures / f"{name}.png")

    phone.shell(f"am start -W -n {APP}/.MainActivity", timeout=90)
    phone.expect("MainActivity")
    shot("1-library")

    # A PDF, handed over as a file manager does.
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "zpdf-check.pdf").write_bytes(drawn_page())
        phone.run("push", str(Path(tmp) / "zpdf-check.pdf"), "/sdcard/Download/zpdf-check.pdf")
    phone.shell("am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file:///sdcard/Download/zpdf-check.pdf",
                check=False)
    phone.shell("content call --uri content://media/ --method scan_volume --arg external_primary", check=False)

    def listed():
        rows = phone.shell("content query --uri content://media/external/file --projection _id:_display_name:_data"
                           " | grep zpdf-check.pdf", check=False)
        return re.search(r"_id=(\d+)", rows)

    number = phone.wait("the PDF in the phone's files", listed, 30)[1]
    phone.shell(f"am start -W -a android.intent.action.VIEW -t application/pdf --grant-read-uri-permission"
                f" -d content://media/external/file/{number} -n {APP}/.MainActivity", timeout=90)
    phone.expect("OfflinePdfActivity")
    shot("2-pdf")

    # The parts that ML Kit does.
    phone.tap(texts["reader_settings"])
    phone.tap(texts["page_text"], scroll=True)
    phone.see(WORD, 60)
    print("ok: the page's text is recognised", flush=True)
    shot("3-text")
    phone.shell("input keyevent BACK")
    phone.tap(texts["back_to_library"])
    phone.expect("MainActivity")
    phone.tap(texts["computer"])
    phone.tap(texts["scan_code"], scroll=True)
    phone.expect("QrPairScannerActivity")
    shot("4-qr")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apk", required=True)
    parser.add_argument("--serial", help="a phone that is attached already")
    parser.add_argument("--image", default=IMAGE)
    parser.add_argument("--pictures", type=Path, help="folder for pictures of the screen")
    parser.add_argument("--slow", type=float, default=1.0, help="wait this many times longer")
    args = parser.parse_args()
    apk = next(iter(sorted(Path().glob(args.apk))), None) if "*" in args.apk else Path(args.apk)
    if apk is None or not apk.is_file():
        raise SystemExit(f"no such file: {args.apk}")
    sdk = Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or "")
    if args.serial:
        check(Phone(sdk / "platform-tools" / "adb", args.serial, args.slow), apk, args.pictures)
        return
    with tempfile.TemporaryDirectory(prefix="zpdf-phone-", ignore_cleanup_errors=True) as folder:
        process, phone = boot(sdk, args.image, Path(folder), args.slow)
        try:
            check(phone, apk, args.pictures)
        finally:
            phone.run("emu", "kill", check=False)
            try:
                process.wait(20)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    sys.exit(main())
