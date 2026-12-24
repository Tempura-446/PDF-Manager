# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Build a standalone, double-clickable ZPDF app with PyInstaller.

    pip install -e ".[build]"
    python packaging/build_app.py

Produces, in dist/:
  - Windows: "ZPDF/ZPDF.exe" (zipped as ZPDF-windows.zip)
  - macOS:   "ZPDF.app"             (zipped as ZPDF-macos.zip)
  - Linux:   "ZPDF/ZPDF"     (zipped as ZPDF-linux.zip)

The app opens in its own window (pywebview). Everything is bundled, OCR's
built-in engine included; Tesseract and Ghostscript (the second OCR engine,
upright pages, PDF/A) stay optional programs on the computer.
"""

import platform
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BUILD = ROOT / "build" / "app"
NAME = "ZPDF"

from pdfmanager.appicon import ICO_SIZES, make_icon  # noqa: E402


def main():
    try:
        import PyInstaller.__main__ as pyinstaller
    except ImportError:
        sys.exit('PyInstaller is not installed: pip install -e ".[build]"')

    BUILD.mkdir(parents=True, exist_ok=True)
    icon = make_icon()
    system = platform.system()
    if system == "Windows":
        icon_path = BUILD / "icon.ico"
        icon.save(icon_path, sizes=ICO_SIZES)
    elif system == "Darwin":
        icon_path = BUILD / "icon.icns"
        icon.save(icon_path)
    else:
        icon_path = BUILD / "icon.png"
        icon.resize((256, 256), Image.LANCZOS).save(icon_path)

    sep = ";" if system == "Windows" else ":"
    args = [
        str(ROOT / "packaging" / "launcher.py"),
        "--name", NAME,
        "--windowed",
        "--noconfirm",
        "--clean",
        "--icon", str(icon_path),
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(BUILD / "work"),
        "--specpath", str(BUILD),
        "--add-data", f"{ROOT / 'pdfmanager' / 'gui.html'}{sep}pdfmanager",
        "--add-data", f"{ROOT / 'pdfmanager' / 'static'}{sep}pdfmanager/static",
        "--add-data", f"{ROOT / 'pdfmanager' / 'locales'}{sep}pdfmanager/locales",
        "--collect-all", "pypdfium2",
        "--collect-all", "pypdfium2_raw",
        "--collect-data", "reportlab",
        "--collect-all", "pikepdf",
        "--collect-data", "pdfminer",  # PDF → Excel: pdfplumber's text engine (its CMaps)
        "--collect-submodules", "fontTools.ttLib",  # it picks a font's tables by name
        "--collect-all", "webview",
        # Digital ID signatures: pyHanko imports parts of itself as needed
        # and ships certificates (.pem) it reads at run time.
        "--collect-submodules", "pyhanko",
        "--collect-data", "pyhanko",
        "--collect-submodules", "pyhanko_certvalidator",
        "--collect-data", "certifi",
        "--collect-submodules", "truststore",
        # OCR's built-in engine: the models ship inside rapidocr as data files,
        # and onnxruntime keeps its shared libraries beside its Python files.
        "--collect-all", "rapidocr",
        "--collect-all", "onnxruntime",
        # Offline PDF translation runtime (CTranslate2 + SentencePiece).
        "--collect-all", "ctranslate2",
        "--collect-all", "sentencepiece",
        # Find the package from the source tree: editable installs use import
        # hooks PyInstaller can't follow.
        "--paths", str(ROOT),
        "--collect-submodules", "pdfmanager",
        # Exclude dev/test and unused heavy GUI/scientific modules from bundles.
        "--exclude-module", "pytest",
        "--exclude-module", "tkinter",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "IPython",
        "--exclude-module", "PyQt6.Qt3DCore",
        "--exclude-module", "PyQt6.Qt3DRender",
        "--exclude-module", "PyQt6.QtMultimedia",
        "--exclude-module", "PyQt6.QtMultimediaWidgets",
        "--exclude-module", "PyQt6.QtSql",
        "--exclude-module", "PyQt6.QtTest",
        "--exclude-module", "PyQt6.QtBluetooth",
        "--exclude-module", "PyQt6.QtNfc",
        "--exclude-module", "PyQt6.QtPdf",
        "--exclude-module", "PyQt6.QtPdfWidgets",
        "--exclude-module", "PyQt6.QtQuick3D",
        "--exclude-module", "PyQt6.QtSensors",
        "--exclude-module", "PyQt6.QtSerialPort",
    ]
    if system == "Darwin":
        args += ["--osx-bundle-identifier", "io.github.pdfmanager"]
    pyinstaller.run(args)

    dist = ROOT / "dist"
    target = dist / (f"{NAME}.app" if system == "Darwin" else NAME)

    # Trim non-essential QtWebEngine locale packs on Linux (keeps en-US + ZPDF UI locales).
    if system == "Linux":
        keep_locales = {
            "en-US.pak", "en-GB.pak", "es.pak", "fr.pak", "de.pak",
            "ja.pak", "zh-CN.pak", "zh-TW.pak", "ko.pak", "pt-BR.pak",
        }
        removed_bytes = 0
        for loc_dir in target.rglob("qtwebengine_locales"):
            if loc_dir.is_dir():
                for pak in loc_dir.glob("*.pak"):
                    if pak.name not in keep_locales:
                        try:
                            removed_bytes += pak.stat().st_size
                            pak.unlink()
                        except OSError:
                            pass
        if removed_bytes:
            print(f"Pruned {removed_bytes / (1024 * 1024):.1f} MB of unused QtWebEngine locale packs")

    label = {"Windows": "windows", "Darwin": "macos"}.get(system, "linux")
    archive_path = dist / f"ZPDF-{label}.zip"
    if system == "Darwin":
        if archive_path.exists():
            archive_path.unlink()
        subprocess.run(
            ["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(target), str(archive_path)],
            check=True,
        )
        archive = str(archive_path)
    else:
        archive = shutil.make_archive(str(dist / f"ZPDF-{label}"), "zip", dist, target.name)
    print(f"\nBuilt {target}\nZipped to {archive}")


if __name__ == "__main__":
    main()
