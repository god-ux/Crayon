# PyInstaller: the floating window (Freefall.exe) and its hidden worker
# (FreefallWorker.exe: the CLI and the listener), sharing one folder.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

root = Path(SPECPATH).parent
icon = str(root / "packaging" / "freefall.ico")

datas, binaries, hidden = [(icon, ".")], [], collect_submodules("freefall") + ["crayon_ui", "crayon_complex"]
# windows_use (CursorTouch, MIT) runs Complex mode; comtypes is its UI Automation layer.
for package in ("freefall", "onnx_asr", "onnxruntime", "sounddevice", "_sounddevice_data", "windows_use", "comtypes"):
    d, b, h = collect_all(package)
    datas, binaries, hidden = datas + d, binaries + b, hidden + h
for distribution in ("freefall", "onnx-asr", "huggingface-hub", "windows-use", "anthropic", "onnxruntime", "numpy"):
    try:
        datas += copy_metadata(distribution)
    except Exception:
        pass

a = Analysis(
    [str(root / "freefall_float.py")],
    pathex=[str(root / "src")],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    excludes=["pytest", "PIL.ImageQt"],
)
pyz = PYZ(a.pure)
window = EXE(pyz, a.scripts, exclude_binaries=True, name="Freefall", console=False, icon=icon)
worker = EXE(pyz, a.scripts, exclude_binaries=True, name="FreefallWorker", console=True, icon=icon)
COLLECT(window, worker, a.binaries, a.datas, name="Freefall")
