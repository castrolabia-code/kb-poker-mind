"""Ayudas para probar la interfaz sin pantalla."""

import time

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QPainter


def pump(ms: int = 30) -> None:
    """Bucle de eventos real. (QTest.qWait retiene el GIL y bloquea a los hilos.)"""
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def settle(win, timeout: float = 20) -> None:
    end = time.time() + timeout
    pump()
    while win.analysis_task.busy or win.media_task.busy:
        assert time.time() < end, "la tarea no terminó"
        pump(10)
    pump()


def compose(win):
    """Imagen del reproductor con su capa encima."""
    pm = win.grab()
    if win.overlay.isVisible():
        p = QPainter(pm)
        p.drawPixmap(win.canvas.pos(), win.overlay.grab())
        p.end()
    return pm
