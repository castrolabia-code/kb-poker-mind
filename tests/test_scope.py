"""El producto no debe poder capturar pantallas, controlar otras aplicaciones ni usar la red."""

import re
from pathlib import Path

SRC = Path(__file__).parent.parent / "src" / "kbpoker"
FORBIDDEN = [
    r"ImageGrab", r"\bmss\b", r"grabWindow", r"BitBlt", r"PrintWindow", r"QScreenCapture",
    r"dxcam", r"EnumWindows", r"FindWindow", r"GetForegroundWindow", r"ReadProcessMemory",
    r"OpenProcess", r"SendInput", r"mouse_event", r"keybd_event", r"SetWindowsHook", r"PostMessage",
    r"pyautogui", r"pynput", r"\bkeyboard\b", r"QCursor\.setPos", r"SetWindowDisplayAffinity",
    r"\bimport socket\b", r"\burllib\b", r"\brequests\b", r"QtNetwork", r"http\.client",
    r"VideoCapture\((?!str\(p\)\))",
]  # fmt: skip


def test_forbidden_apis_absent():
    hits = []
    for f in SRC.rglob("*.py"):
        text = f.read_text(encoding="utf-8")
        hits += [f"{f.name}: {p}" for p in FORBIDDEN if re.search(p, text)]
    assert hits == []


def test_hands_are_never_written():
    """Los únicos puntos de escritura son la configuración y el informe de autocomprobación."""
    writers = {
        f.name
        for f in SRC.rglob("*.py")
        if re.search(
            r"write_text|write_bytes|open\([^)]*['\"]w|imwrite|\.save\(", f.read_text("utf-8")
        )
    }
    assert writers <= {"config.py", "selftest.py", "app.py"}
    app = (SRC / "app.py").read_text("utf-8")
    assert set(re.findall(r"(\w+)\.save\(", app)) == {"config"}
