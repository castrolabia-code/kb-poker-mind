"""Zona de reproducción: muestra un fotograma o dibuja la mesa de un escenario."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from kbpoker.core.cards import SUIT_SYMBOLS, card_str
from kbpoker.core.state import TableState
from kbpoker.stats.metrics import format_amount
from kbpoker.vision.layout import ASPECT, Rect, default_layout

from . import theme
from .geometry import fit, slot_of

SUIT_COLOR = {"s": "#1B1F23", "h": "#D32F3A", "d": "#1F63C9", "c": "#1E8A45"}


class Canvas(QWidget):
    resized = Signal()
    files_dropped = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setMinimumSize(480, 332)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.image: QImage | None = None
        self.state: TableState | None = None
        self.unit = "bb"
        self.message = "Arrastra aquí un historial, una imagen o un video de una mano finalizada"

    def sizeHint(self) -> QSize:
        return QSize(1080, 745)

    def show_state(self, state: TableState | None) -> None:
        self.image, self.state = None, state
        self.update()

    def show_frame(self, bgr: np.ndarray) -> None:
        h, w = bgr.shape[:2]
        self.image = QImage(bgr.data, w, h, w * 3, QImage.Format.Format_BGR888).copy()
        self.state = None
        self.update()

    def content_rect(self) -> QRectF:
        """Área ocupada por el fotograma o la mesa dentro del lienzo."""
        cw, ch = (self.image.width(), self.image.height()) if self.image else (ASPECT, 1.0)
        return QRectF(*fit(cw, ch, self.width(), self.height()))

    def to_px(self, r: Rect) -> QRectF:
        c = self.content_rect()
        return QRectF(c.x() + r[0] * c.width(), c.y() + r[1] * c.height(),
                      r[2] * c.width(), r[3] * c.height())  # fmt: skip

    # --- eventos
    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.resized.emit()

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls() and e.mimeData().urls()[0].isLocalFile():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        self.files_dropped.emit(e.mimeData().urls()[0].toLocalFile())

    # --- pintura
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        p.fillRect(self.rect(), QColor("#0F1416"))
        if self.image is not None:
            p.drawImage(self.content_rect(), self.image)
        elif self.state is not None:
            self._table(p, self.state)
        else:
            self._felt(p)
            p.setPen(QColor(theme.MUTED))
            f = QFont(self.font())
            f.setPixelSize(15)
            p.setFont(f)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.message)
        p.end()

    def _felt(self, p: QPainter) -> None:
        r = self.to_px((0.075, 0.105, 0.85, 0.76))
        g = QRadialGradient(r.center(), r.width() * 0.6)
        g.setColorAt(0, QColor(theme.FELT))
        g.setColorAt(1, QColor(theme.FELT_EDGE))
        p.setBrush(g)
        p.setPen(QPen(QColor("#2A4644"), max(1.0, r.width() * 0.004)))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)

    def _text(self, p: QPainter, r: QRectF, s: str, color: str, k: float = 0.62, bold=False):
        f = QFont(self.font())
        f.setPixelSize(max(8, round(r.height() * k)))
        f.setBold(bold)
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, s)

    def _card(self, p: QPainter, r: QRectF, card: int | None) -> None:
        rad = r.width() * 0.10
        p.setPen(Qt.PenStyle.NoPen)
        if card is None:
            p.setBrush(QColor("#3B4A63"))
            p.drawRoundedRect(r, rad, rad)
            m = r.width() * 0.10
            p.setPen(QPen(QColor("#62759A"), max(1.0, r.width() * 0.02)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(m, m, -m, -m), rad * 0.6, rad * 0.6)
            return
        rank, suit = card_str(card)
        p.setBrush(QColor("#FAFAF7"))
        p.drawRoundedRect(r, rad, rad)
        f = QFont(self.font())
        f.setBold(True)
        f.setPixelSize(max(9, round(r.height() * 0.40)))
        p.setFont(f)
        p.setPen(QColor(SUIT_COLOR[suit]))
        top = QRectF(r.x() + r.width() * 0.09, r.y() + r.height() * 0.03, r.width(), r.height() / 2)
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        p.drawText(top, left, rank.replace("T", "10"))
        f.setPixelSize(max(9, round(r.height() * 0.44)))
        p.setFont(f)
        p.drawText(top.translated(0, r.height() * 0.46), left, SUIT_SYMBOLS[suit])

    def _table(self, p: QPainter, s: TableState) -> None:
        self._felt(p)
        lay = default_layout(s.n_seats)
        amt = lambda v: format_amount(v, self.unit, s.big_blind, s.currency)  # noqa: E731
        for i, c in enumerate(s.board):
            self._card(p, self.to_px(lay[f"board{i}"]), c)
        if s.pot:
            self._text(p, self.to_px(lay["pot"]), f"Bote {amt(s.pot)}", theme.TEXT)
        pos = s.positions()
        for pl in s.players:
            slot = slot_of(s, pl.seat)
            r_stack = self.to_px(lay[f"seat{slot}.stack"])
            if pl.empty:
                self._text(p, r_stack, "Vacío", "#4F6361")
                continue
            p.setOpacity(0.40 if pl.folded else 1.0)
            if pl.in_hand:
                show = pl.cards if pl.cards and (pl.seat == s.hero or pl.revealed) else (None, None)
                for i in (0, 1):
                    self._card(p, self.to_px(lay[f"seat{slot}.card{i}"]), show[i])
            acting = s.to_act == pl.seat
            p.setPen(QPen(QColor(theme.TEXT if acting else "#33484A"), 1.6 if acting else 1))
            p.setBrush(QColor("#141B1E"))
            p.drawRoundedRect(r_stack, 5, 5)
            label = "All-in" if pl.all_in else amt(pl.stack)
            self._text(p, r_stack, f"{pos.get(pl.seat, '')}  {label}", theme.TEXT, 0.52)
            p.setOpacity(1.0)
            if pl.bet > 0:
                self._text(
                    p, self.to_px(lay[f"seat{slot}.bet"]), amt(pl.bet), "#E8DFB8", 0.60, True
                )
            if pl.seat == s.button:
                b = self.to_px(lay[f"seat{slot}.button"])
                rad = min(b.width(), b.height()) * 0.34
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#EFEBDD"))
                p.drawEllipse(QPointF(b.center()), rad, rad)
                self._text(p, b, "D", theme.INK, 0.34, True)
