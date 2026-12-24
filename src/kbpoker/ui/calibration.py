"""Calibración manual: mover y redimensionar las zonas de lectura sobre la imagen."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from kbpoker.vision.layout import Rect

from . import theme

COLORS = {"card": "#FFD93B", "boar": "#FFD93B", "stac": "#7FD1FF", "bet": "#8BE28B",
          "butt": "#FF9736", "pot": "#C9C2FF"}  # fmt: skip
TITLES = {"stack": "fichas", "bet": "apuesta", "button": "D", "card0": "", "card1": ""}


class Calibrator(QWidget):
    """Arrastrar mueve el grupo (asiento o mesa); con Mayús, solo la zona.

    La esquina inferior derecha redimensiona. Clic derecho no hace nada.
    """

    def __init__(self, canvas, layout: dict[str, Rect]) -> None:
        super().__init__(canvas)
        self.canvas = canvas
        self.layout_ = dict(layout)
        self._drag: tuple[str, str, QPointF] | None = None
        self.setMouseTracking(True)
        self.setAccessibleName("Zonas de lectura")
        self.setGeometry(canvas.rect())
        canvas.resized.connect(self._fit)
        self.show()

    def _fit(self) -> None:
        self.setGeometry(self.canvas.rect())

    def set_layout(self, layout: dict[str, Rect]) -> None:
        self.layout_ = dict(layout)
        self.update()

    def group(self, name: str) -> list[str]:
        if name.startswith("board"):
            return [k for k in self.layout_ if k.startswith("board")]
        if "." in name:
            head = name.split(".")[0] + "."
            return [k for k in self.layout_ if k.startswith(head)]
        return [name]

    def _hit(self, pos: QPointF) -> tuple[str, str] | None:
        for name in reversed(list(self.layout_)):
            r = self.canvas.to_px(self.layout_[name])
            corner = QRectF(r.right() - 7, r.bottom() - 7, 14, 14)
            if corner.contains(pos):
                return name, "size"
            if r.contains(pos):
                return name, "move"
        return None

    def mousePressEvent(self, e) -> None:
        hit = self._hit(e.position())
        if hit and e.button() == Qt.MouseButton.LeftButton:
            self._drag = (*hit, e.position())

    def mouseMoveEvent(self, e) -> None:
        if self._drag is None:
            hit = self._hit(e.position())
            shape = Qt.CursorShape.ArrowCursor
            if hit:
                shape = (Qt.CursorShape.SizeFDiagCursor if hit[1] == "size"
                         else Qt.CursorShape.SizeAllCursor)  # fmt: skip
            self.setCursor(shape)
            return
        name, mode, last = self._drag
        c = self.canvas.content_rect()
        dx = (e.position().x() - last.x()) / c.width()
        dy = (e.position().y() - last.y()) / c.height()
        alone = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if mode == "size":
            # Todas las cartas comparten tamaño.
            kind = name.split(".")[-1].rstrip("01234")
            for k, r in self.layout_.items():
                if k == name or (not alone and k.split(".")[-1].rstrip("01234") == kind):
                    self.layout_[k] = (r[0], r[1], max(0.01, r[2] + dx), max(0.01, r[3] + dy))
        else:
            for k in [name] if alone else self.group(name):
                r = self.layout_[k]
                self.layout_[k] = (r[0] + dx, r[1] + dy, r[2], r[3])
        self._drag = (name, mode, e.position())
        self.update()

    def mouseReleaseEvent(self, _e) -> None:
        self._drag = None

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 70))
        for name, r in self.layout_.items():
            part = name.split(".")[-1]
            q = self.canvas.to_px(r)
            col = QColor(COLORS.get(part[:4], theme.TEXT))
            p.setPen(QPen(col, 1.4))
            p.drawRect(q)
            p.fillRect(QRectF(q.right() - 4, q.bottom() - 4, 6, 6), col)
            text = TITLES.get(part, "bote" if part == "pot" else "")
            if part == "stack":
                text = f"{int(name[4]) + 1} · fichas"
            if text:
                p.drawText(q.adjusted(3, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, text)
        p.end()
