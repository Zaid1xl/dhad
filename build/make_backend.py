"""Puts Python, the packages and the translation service into dist/python, ready for the installer.

Part of `npm run build:exe`. The result needs nothing installed on the user's PC.
"""

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
TARGET = ROOT / "dist" / "python"
PACKAGES = TARGET / "Lib" / "site-packages"

# Parts of Python the service never uses.
SKIP = ("__pycache__", "site-packages", "test", "tkinter", "idlelib", "turtledemo", "ensurepip", "_test*.pyd", "_tkinter.pyd", "tcl*.dll", "tk*.dll", "*.pdb")  # fmt: skip
SKIP_AT_TOP = {"include", "libs", "Scripts", "share", "tcl"}
# Video files, which the app never opens, and tools for developers.
UNUSED = (
    "cv2/opencv_videoio_ffmpeg*.dll", "**/*.pyi", "**/*.lib", "bin", "numpy/**/tests",
    "onnxruntime/tools", "onnxruntime/transformers", "onnxruntime/quantization",
)  # fmt: skip
# Thousands of tiny files each. In one archive, installing takes a fraction of the time.
ZIPPED = ("anthropic", "openai")
# Windows cannot move or delete paths over 260 characters, which would make updating fail. The rest is
# for the user's own folder names.
LONGEST = 160
# Microsoft's C++ runtime. Text recognition and the offline engine need it, and a new PC may lack it.
RUNTIME = ("msvcp140.dll", "msvcp140_1.dll")
CHECK = """
import cv2, ctranslate2, sentencepiece, onnxruntime, windows_capture, rapidocr, keyring, sys
import anthropic, openai, google.genai, deep_translator, fontTools.ttLib, arabic_reshaper, bidi
import zstandard, subprocess, cryptography.hazmat.primitives.ciphers
import taarib.api, taarib.files.fonts as fonts, taarib.live.ocr as ocr, taarib.files.unreal.pak as pak
assert pak._OODLE.with_name("LICENSE.txt").is_file()
assert subprocess.run([sys.executable, "-I", "-B", pak._OODLE], input=b"").returncode == 0
assert all(p.lower().startswith(sys.prefix.lower()) for p in sys.path), sys.path
assert fonts._FOLDER.is_dir()
import UnityPy, UnityPy.UnityPyBoost, taarib.files.unity.search, taarib.files.unity.drawing as drawing
from UnityPy.helpers import Tpk, UnityVersion
for kind in (28, 21, 128):  # the texture, material and font of Unity, described in UnityPy's own data file
    assert Tpk.get_typetree_node(kind, UnityVersion.UnityVersion.from_str("2019.4.36f1")).m_Children
assert drawing.letter(fonts.replacement("cairo", ""), 0xFE91, 32, 5, 4165).pixels.max() > 127
assert "fmod_toolkit" not in sys.modules
assert "WinVault" in type(keyring.get_keyring()).__name__ or keyring.get_keyring().priority >= 1
ocr.warm_up()
"""


def run(*command: str | Path) -> None:
    subprocess.run([str(part) for part in command], check=True, cwd=ROOT)


def copy_python(source: Path) -> None:
    def ignore(folder: str, names: list[str]) -> set[str]:
        skipped = shutil.ignore_patterns(*SKIP)(folder, names)
        return skipped | (SKIP_AT_TOP & set(names) if Path(folder) == source else set())

    shutil.copytree(source, TARGET, ignore=ignore)


def main() -> None:
    if TARGET.exists():
        shutil.rmtree(TARGET)
    print("Copying Python…", flush=True)
    copy_python(Path(sys.base_prefix).resolve())
    PACKAGES.mkdir()

    print("Installing packages…", flush=True)
    wanted = ROOT / "dist" / "requirements.txt"
    run("uv", "export", "--quiet", "--project", "backend", "--frozen", "--no-dev", "--output-file", wanted)
    run("uv", "pip", "install", "--quiet", "--no-deps", "--link-mode", "copy",
        "--python", sys.base_prefix + "/python.exe", "--target", PACKAGES, "-r", wanted)  # fmt: skip
    wanted.unlink()
    for pattern in UNUSED:
        for path in list(PACKAGES.glob(pattern)):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    shutil.copytree(ROOT / "backend" / "taarib", PACKAGES / "taarib", ignore=shutil.ignore_patterns("__pycache__"))

    system = Path(os.environ["SystemRoot"], "System32")
    for name in RUNTIME:
        if not (system / name).is_file():
            sys.exit(f"{name} not found. Run: winget install Microsoft.VCRedist.2015+.x64")
        shutil.copy2(system / name, TARGET / name)

    print("Compiling and checking…", flush=True)
    python = TARGET / "python.exe"
    # -b puts the compiled file next to its source, which can then go: half the files.
    subprocess.run(
        [python, "-I", "-B", "-W", "ignore", "-m", "compileall", "-q", "-b", "-j", "4", TARGET / "Lib"],
        stdout=subprocess.DEVNULL,  # a few packages ship files for other Python versions
    )
    for source in list((TARGET / "Lib").rglob("*.py")):
        # OpenCV reads its own source files when it starts.
        # The Oodle helper is a program of its own, which Dhad starts by this name (unreal/pak.py).
        if source.with_suffix(".pyc").exists() and not {"cv2", "oodle"} & set(source.parts):
            source.unlink()
    with zipfile.ZipFile(PACKAGES / "packages.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for name in ZIPPED:
            for path in sorted((PACKAGES / name).rglob("*")):
                # Folders too: Python needs the entry to find packages without an __init__ file.
                archive.write(path, path.relative_to(PACKAGES))
            shutil.rmtree(PACKAGES / name)
    (PACKAGES / "packages.pth").write_text("packages.zip\n")

    run(python, "-I", "-B", "-X", "utf8", "-c", CHECK)
    files = [f for f in TARGET.rglob("*") if f.is_file()]
    longest = max((str(Path("resources", f.relative_to(TARGET.parent))) for f in files), key=len)
    if len(longest) > LONGEST:
        sys.exit(f"This path is too long to install safely ({len(longest)} characters): {longest}")
    size = sum(f.stat().st_size for f in files)
    print(f"Ready: {TARGET.relative_to(ROOT)}, {len(files)} files, {size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
