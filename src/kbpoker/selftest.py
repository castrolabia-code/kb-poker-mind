"""Autocomprobación del programa instalado: `KB-POKER-MIND.exe --self-test informe.json`.

Ejercita datos, motor, OCR, visión y capa dentro del ejecutable empaquetado y mide
tiempo y memoria del propio proceso. Devuelve 0 solo si todo pasa.
"""

from __future__ import annotations

import json
import os
import platform
import sys
import time
from pathlib import Path

HAND = """Poker Hand #TEST1: Hold'em No Limit ($0.05/$0.10) - 2024/03/01 12:00:00
Table 'T' 6-max Seat #1 is the button
Seat 1: a ($10 in chips)
Seat 2: b ($10 in chips)
Seat 3: Hero ($10 in chips)
b: posts small blind $0.05
Hero: posts big blind $0.1
*** HOLE CARDS ***
Dealt to Hero [Ah Kd]
a: raises $0.2 to $0.3
b: folds
Hero: calls $0.2
*** FLOP *** [As 7c 2d]
Hero: checks
a: bets $0.4
Hero: calls $0.4
*** TURN *** [As 7c 2d] [Td]
Hero: checks
a: checks
*** RIVER *** [As 7c 2d Td] [3h]
Hero: checks
a: checks
*** SHOWDOWN ***
*** SUMMARY ***
Total pot $1.45 | Rake $0
"""


def memory_mb() -> float | None:
    """Memoria residente de ESTE proceso."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (n, ctypes.c_size_t)
                for n in ("peak_ws", "ws", "a", "b", "c", "d", "pagefile", "peak_pagefile")
            ]

        c = Counters()
        c.cb = ctypes.sizeof(c)
        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        if not k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb):
            return None
        return c.ws / 2**20
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE") / 2**20
    except (OSError, ValueError):
        return None


def run(argv: list[str]) -> int:
    t0 = time.perf_counter()
    i = argv.index("--self-test")
    out_path = Path(argv[i + 1]) if len(argv) > i + 1 else Path("self-test.json")
    report: dict = {"sistema": platform.platform(), "pruebas": {}, "ms": {}, "memoria_mb": {}}
    checks = report["pruebas"]

    def mark(name: str) -> None:
        report["ms"][name] = round((time.perf_counter() - t0) * 1000)
        m = memory_mb()
        report["memoria_mb"][name] = None if m is None else round(m, 1)

    try:
        from PySide6.QtCore import QEventLoop, QTimer
        from PySide6.QtGui import QImage, QPainter

        from kbpoker import app as appmod
        from kbpoker.core.cards import parse_cards
        from kbpoker.core.history import parse_text

        app = appmod.make_app(argv[:1])
        win = appmod.Player()
        win.settings.__init__()  # valores de fábrica, sin tocar los del usuario
        win.settings.mode = "avanzado"
        win._write_settings = lambda: None
        win.resize(1120, 806)
        win.show()

        def pump(ms: int) -> None:
            loop = QEventLoop()
            QTimer.singleShot(ms, loop.quit)
            loop.exec()

        def settle() -> None:
            end = time.time() + 30
            pump(20)
            while (win.analysis_task.busy or win.media_task.busy) and time.time() < end:
                pump(10)
            pump(50)

        pump(200)
        checks["icono"] = not app.windowIcon().isNull()
        mark("ventana lista")

        hands, errors = parse_text(HAND)
        checks["historial"] = len(hands) == 1 and not errors
        win.hands = hands
        win._show_hand()
        settle()
        mark("primer análisis")
        for _ in range(4):
            win.step(1)
            settle()
        checks["capa visible"] = win.overlay.isVisible()
        checks["porcentajes y acción"] = {x.key for x in win.overlay.labels} >= {
            "hero", "seat4", "action", "detail",
        }  # fmt: skip
        pm = win.grab()
        p = QPainter(pm)
        p.drawPixmap(win.canvas.pos(), win.overlay.grab())
        p.end()
        pm.save(str(out_path.with_suffix(".png")))

        # La mesa dibujada con la tipografía real del sistema se lee con la visión.
        import numpy as np

        from kbpoker.vision.layout import default_layout

        img = win.canvas.grab().toImage().convertToFormat(QImage.Format.Format_BGR888)
        a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
        bgr = a[:, : img.width() * 3].reshape(img.height(), img.width(), 3).copy()
        c = win.canvas.content_rect()
        k = img.width() / win.canvas.width()
        x, y, w, h = (round(v * k) for v in (c.x(), c.y(), c.width(), c.height()))
        rec = win._get_recognizer().recognize(bgr[y : y + h, x : x + w], default_layout(6), 6)
        checks["visión: mesa"] = rec.state.board == parse_cards("As 7c 2d")
        checks["visión: mano"] = list(rec.state.player(1).cards or ()) == parse_cards("Ah Kd")
        pot = rec.readings.get("pot")
        checks["OCR: bote"] = pot is not None and pot.value == 10.5
        report["ocr"] = pot.text if pot else None
        report["avisos"] = rec.critical + rec.warnings
        mark("visión y OCR")

        pump(1500)  # deja terminar a los hilos de OCR y NumPy
        cpu0 = time.process_time()
        pump(2000)
        report["cpu_en_reposo_pct"] = round((time.process_time() - cpu0) / 2.0 * 100, 1)
        mark("reposo")
        win.shutdown()
        win.close()
    except Exception as exc:  # el informe debe existir aunque algo falle
        import traceback

        checks["sin excepciones"] = False
        report["error"] = f"{exc}\n{traceback.format_exc()}"
    ok = all(checks.values())
    report["correcto"] = ok
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if ok else 1
