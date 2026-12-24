# -*- mode: python ; coding: utf-8 -*-
# pyinstaller --noconfirm packaging/kbpoker.spec
import importlib.metadata as md
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_delvewheel_libs_directory

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "src"))
from kbpoker import APP_NAME, VENDOR, __version__  # noqa: E402

NAME = "KB-POKER-MIND"
datas = [
    (str(ROOT / "src/kbpoker/data"), "kbpoker/data"),
    (str(ROOT / "packaging/licenses"), "licenses"),
    (str(ROOT / "THIRD_PARTY_LICENSES.md"), "licenses"),
    (str(ROOT / "LICENSE"), "licenses"),
]
# Textos de licencia que cada paquete trae consigo.
for dist in ("numpy", "opencv-python-headless", "tesserocr"):
    for f in md.files(dist) or []:
        if ".dist-info" in str(f) and re.search(r"licen[sc]e|copying|notice|copyright", str(f), re.I):
            src = Path(f.locate())
            if src.is_file():
                rel = str(f.parent).replace("\\", "/").split(".dist-info", 1)[1]
                rel = rel.replace("/licenses", "").replace("/.wheel-licenses", "")
                datas.append((str(src), f"licenses/{dist}{rel}"))
binaries = []
if sys.platform == "win32":
    datas, binaries = collect_delvewheel_libs_directory("tesserocr", datas=datas, binaries=binaries)

a = Analysis(
    [str(ROOT / "packaging/entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=[],
    excludes=[
        "tkinter", "PIL", "pytest", "unittest", "pydoc", "sqlite3", "lib2to3",
        "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL",
        "numpy.f2py", "numpy.testing", "IPython", "matplotlib",
    ],
    optimize=1,
)
# Bibliotecas de Qt que una interfaz de QtWidgets no usa. La red queda fuera a propósito.
DROP = re.compile(
    r"opengl32sw|d3dcompiler|Qt6?(Network|Qml|Quick|OpenGL|Pdf|VirtualKeyboard|Svg)|"
    r"qtls|tls[\\/]|platforminputcontexts|translations[\\/](?!qtbase_es)", re.I,
)
a.binaries = [b for b in a.binaries if not DROP.search(b[0])]
a.datas = [d for d in a.datas if not DROP.search(d[0])]

version = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    v = tuple(int(x) for x in __version__.split(".")) + (0,)
    version = VSVersionInfo(
        ffi=FixedFileInfo(filevers=v, prodvers=v),
        kids=[
            StringFileInfo([StringTable("0C0A04B0", [
                StringStruct("CompanyName", VENDOR), StringStruct("FileDescription", APP_NAME),
                StringStruct("FileVersion", __version__), StringStruct("ProductName", APP_NAME),
                StringStruct("ProductVersion", __version__),
                StringStruct("LegalCopyright", f"© 2026 {VENDOR}"),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0C0A, 1200])]),
        ],
    )
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name=NAME, console=False, upx=False,
    icon=str(ROOT / "src/kbpoker/data/icon.ico"),
    version=version,
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name=NAME)
