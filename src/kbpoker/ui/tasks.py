"""Trabajo en segundo plano: una tarea a la vez, cancelable, y ningún hilo en reposo."""

from __future__ import annotations

import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal

from kbpoker.stats.equity import Cancelled, CancelToken


class _Bridge(QObject):
    done = Signal(object)


class _Job(QRunnable):
    def __init__(self, fn: Callable[[CancelToken], Any], token: CancelToken, bridge: _Bridge):
        super().__init__()
        self.fn, self.token, self.bridge = fn, token, bridge

    def run(self) -> None:
        try:
            self.token.check()
            out = ("ok", self.fn(self.token))
        except Cancelled:
            out = ("cancelled", None)
        except Exception as exc:  # la interfaz decide cómo mostrarlo
            exc.__notes__ = [*getattr(exc, "__notes__", []), traceback.format_exc()]
            out = ("error", exc)
        self.bridge.done.emit((self.token, out))


class TaskRunner(QObject):
    """`run` cancela lo anterior; solo llega el resultado de la última tarea."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._pool.setExpiryTimeout(5000)
        self._bridge = _Bridge(self)
        self._bridge.done.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self._token: CancelToken | None = None
        self._ok: Callable[[Any], None] | None = None
        self._err: Callable[[Exception], None] | None = None

    @property
    def busy(self) -> bool:
        return self._token is not None

    def run(self, fn, ok, err) -> None:
        self.cancel()
        self._token, self._ok, self._err = CancelToken(), ok, err
        self._pool.start(_Job(fn, self._token, self._bridge))

    def cancel(self) -> None:
        if self._token is not None:
            self._token.cancel()
            self._token = None

    def shutdown(self) -> None:
        self.cancel()
        self._pool.clear()
        self._pool.waitForDone(5000)

    def _finish(self, payload) -> None:
        token, (kind, value) = payload
        if token is not self._token:  # resultado obsoleto
            return
        self._token = None
        if kind == "ok" and self._ok:
            self._ok(value)
        elif kind == "error" and self._err:
            self._err(value)
