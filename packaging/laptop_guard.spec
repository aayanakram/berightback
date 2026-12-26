# Builds the app folder: pyinstaller packaging/laptop_guard.spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

root = Path(SPECPATH).parent
package = root / "laptop_guard"

a = Analysis(
    [str(root / "BeRightBack.pyw")],
    pathex=[str(root)],
    binaries=collect_dynamic_libs("mediapipe"),
    datas=[(str(package / "models"), "laptop_guard/models"),
           (str(package / "default_config.yaml"), "laptop_guard"),
           (str(package / "icon.ico"), "laptop_guard"),
           *collect_data_files("mediapipe", include_py_files=False),
           *collect_data_files("customtkinter")],
    # Chosen at run time, so PyInstaller cannot see them.
    hiddenimports=["laptop_guard.system.windows", "laptop_guard.system.linux", "PIL._tkinter_finder",
                   *(f"{module}.{system}" for system in ("_win32", "_xorg")
                     for module in ("pynput.keyboard", "pynput.mouse", "pystray"))],
    # MediaPipe asks for these, but not for finding faces. Without them the app is far smaller.
    excludes=["jax", "jaxlib", "scipy", "sentencepiece", "pytest", "IPython", "PyQt5", "PySide6"],
)
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="BeRightBack", console=False,
          icon=str(package / "icon.ico"), upx=False)
COLLECT(exe, a.binaries, a.datas, name="BeRightBack", upx=False)
