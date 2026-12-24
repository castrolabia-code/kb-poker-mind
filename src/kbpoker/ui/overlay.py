"""Capa transparente anclada al reproductor propio.

Ventana sin marco, propiedad del reproductor: se mueve, se minimiza y se cierra con
él. No acepta clics salvo en el modo «mover etiquetas». No conoce ninguna otra
ventana del sistema.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from kbpoker.config import Settings
from kbpoker.core.state import TableState
from kbpoker.strategy import explain
from kbpoker.strategy.engine import Analysis
from kbpoker.vision.layout import Rect

from . import theme
from .geometry import slot_of


@dataclass
class Line:
    text: str
    color: str
    scale: float = 1.0
    bold: bool = False


@dataclass
class Label:
    key: str
    lines: list[Line]
    anchor: QPointF  # centro-inferior preferido
    size: float
    kind: str = "pct"  # pct | action | detail
    rect: QRectF = field(default_factory=QRectF)


class Overlay(QWidget):
    offsets_changed = Signal()

    def __init__(self, owner: QWidget, settings: Settings) -> None:
        super().__init__(owner)
        self.settings = settings
        self.labels: list[Label] = []
        self.moving = False
        self._drag: tuple[Label, QPointF] | None = None
        self._args: tuple | None = None
        self.ai_text: str | None = None
        self._flags()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

    def _flags(self) -> None:
        f = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
        f |= Qt.WindowType.NoDropShadowWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus
        if not self.moving:
            f |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(f)

    def set_moving(self, on: bool) -> None:
        if on == self.moving:
            return
        geo, vis = self.geometry(), self.isVisible()
        self.moving = on
        self._flags()  # cambiar las opciones recrea la ventana nativa
        self.setGeometry(geo)
        if vis:
            self.show()

    # --- contenido ------------------------------------------------------
    def clear(self) -> None:
        self._args, self.labels, self.ai_text = None, [], None
        self.update()

    def set_analysis(
        self, state: TableState, an: Analysis, layout: dict[str, Rect], content: QRectF
    ) -> None:
        """`content`: área del fotograma en coordenadas de la capa."""
        self._args = (state, an, layout, content)
        self.rebuild()

    def rebuild(self) -> None:
        if self._args is None:
            return
        state, an, layout, c = self._args
        s = self.settings

        def px(r: Rect) -> QRectF:
            return QRectF(c.x() + r[0] * c.width(), c.y() + r[1] * c.height(),
                          r[2] * c.width(), r[3] * c.height())  # fmt: skip

        labels: list[Label] = []
        occupied = [px(layout[f"board{i}"]) for i in range(len(state.board))] + [px(layout["pot"])]
        for p in state.players:
            slot = slot_of(state, p.seat)
            cards = px(layout[f"seat{slot}.card0"]).united(px(layout[f"seat{slot}.card1"]))
            if not p.empty:
                occupied += [px(layout[f"seat{slot}.stack"])] + ([cards] if p.in_hand else [])
                if p.bet > 0:
                    occupied.append(px(layout[f"seat{slot}.bet"]))
            res = an.seats.get(p.seat)
            is_hero = p.seat == state.hero
            if res is None or not (s.show_hero if is_hero else s.show_rivals):
                continue
            size = cards.height() * (0.34 if is_hero else 0.27) if s.auto_size else s.font_size
            text = f"{100 * res.win:.0f}%"
            if not res.known:  # cartas ocultas: es una estimación, no un dato
                text = "≈" + text
            color = theme.win_color(res.win).name()
            anchor = QPointF(cards.center().x(), cards.top() - 3)
            labels.append(Label("hero" if is_hero else f"seat{slot}",
                                [Line(text, color, 1.0, True)], anchor, max(size, 10)))  # fmt: skip
        hero = state.hero
        if hero is not None and s.show_action and an.recommendation is not None:
            base = c.height() * 0.034 if s.auto_size else s.font_size
            title = explain.action_text(an, s.unit, with_amount=s.mode == "avanzado")
            lines = [Line(title, theme.ACTION, 1.0, True)]
            if s.mode != "minimalista":
                width = c.width() * 0.29
                text = self.ai_text or explain.brief(an, hero)
                lines += self._wrap(text, theme.TEXT, 0.66, base, width)
            board = px(layout["board2"])
            anchor = QPointF(board.center().x(), board.bottom() + c.height() * 0.028)
            labels.append(Label("action", lines, anchor, max(base, 11), "action"))
            if s.mode == "avanzado":
                width = c.width() * 0.27
                size = max((c.height() * 0.0195) if s.auto_size else s.font_size * 0.6, 9)
                detail: list[Line] = []
                for i, t in enumerate(self._condense(explain.advanced(an, hero, s.unit))):
                    detail += self._wrap(
                        t, theme.ACTION if i == 0 else theme.TEXT, 1.0, size, width
                    )
                labels.append(Label("detail", detail, QPointF(), size, "detail"))
        elif an.warnings and s.show_action:
            base = c.height() * 0.022 if s.auto_size else s.font_size * 0.7
            board = px(layout["board2"])
            anchor = QPointF(board.center().x(), board.bottom() + c.height() * 0.035)
            lines = self._wrap(an.warnings[0], theme.TEXT, 1.0, base, c.width() * 0.36)
            labels.append(Label("action", lines, anchor, max(base, 10), "action"))
        self._place(labels, occupied, c, state.n_seats)
        self.labels = labels
        self.update()

    @staticmethod
    def _condense(lines: list[str]) -> list[str]:
        """Agrupa los asientos con el mismo rango supuesto para no llenar la pantalla."""
        groups: dict[str, list[str]] = {}
        for ln in lines:
            if m := re.match(r"Asiento (\d+): (.+)", ln):
                groups.setdefault(m[2], []).append(m[1])
        out: list[str] = []
        for ln in lines:
            m = re.match(r"Asiento (\d+): (.+)", ln)
            if m is None:
                out.append(ln)
            elif groups[m[2]][0] == m[1]:
                seats = groups[m[2]]
                out.append(f"Asiento{'s' * (len(seats) > 1)} {', '.join(seats)}: {m[2]}")
        return out

    def _font(self, line: Line, size: float) -> QFont:
        f = QFont(self.font())
        f.setPixelSize(max(8, round(size * line.scale)))
        f.setWeight(QFont.Weight.Bold if line.bold else QFont.Weight.Medium)
        return f

    def _wrap(self, text: str, color: str, scale: float, size: float, width: float) -> list[Line]:
        fm = QFontMetricsF(self._font(Line("", color, scale), size))
        out, cur = [], ""
        # Un número no se separa de su unidad.
        text = re.sub(r"(?<=\d) (?=%|BB)", "\u00a0", text)
        for w in text.split(" "):
            t = f"{cur} {w}".strip()
            if cur and fm.horizontalAdvance(t) > width:
                out.append(Line(cur, color, scale))
                cur = w
            else:
                cur = t
        return [*out, Line(cur, color, scale)] if cur else out

    def _measure(self, lb: Label) -> tuple[float, float]:
        w = h = 0.0
        for ln in lb.lines:
            fm = QFontMetricsF(self._font(ln, lb.size))
            w = max(w, fm.horizontalAdvance(ln.text))
            h += fm.height()
        pad = lb.size * (0.30 if lb.kind == "pct" else 0.6)
        return w + 2 * pad, h + (0 if lb.kind == "pct" else pad)

    def _place(self, labels: list[Label], occupied: list[QRectF], c: QRectF, n: int) -> None:
        """Posición automática (evitando solapes) más el desplazamiento del usuario."""
        taken = list(occupied)
        for lb in labels:
            w, h = self._measure(lb)
            if lb.kind == "pct":
                r = QRectF(lb.anchor.x() - w / 2, lb.anchor.y() - h, w, h)
                if r.top() < c.top():  # asientos superiores: no salirse del fotograma
                    r.moveTop(c.top())
            elif lb.kind == "action":
                r = QRectF(lb.anchor.x() - w / 2, lb.anchor.y(), w, h)
            else:
                m = 8
                xs = (self.width() - w - m, m)
                ys = (self.height() - h - m, m, c.center().y() - h / 2)
                cands = [QRectF(x, y, w, h) for y in ys for x in xs]
                r = min(cands, key=lambda q: sum(_area(q.intersected(t)) for t in taken))
            off = self.settings.offsets.get(f"{n}:{lb.key}")
            if off:
                r.translate(off[0] * c.width(), off[1] * c.height())
            r.moveLeft(min(max(r.left(), 0), max(0.0, self.width() - w)))
            r.moveTop(min(max(r.top(), 0), max(0.0, self.height() - h)))
            lb.rect = r
            taken.append(r)

    # --- pintura --------------------------------------------------------
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self.settings
        if self.moving:  # superficie casi invisible para recibir el ratón
            p.fillRect(self.rect(), QColor(0, 0, 0, 40))
        for lb in self.labels:
            p.setOpacity(1.0)
            if s.box or lb.kind == "detail":
                bg = QColor(theme.INK)
                floor = 0.72 if lb.kind == "detail" else 0.0
                bg.setAlphaF(max(floor, s.box_opacity / 100))
                p.setBrush(bg)
                p.setPen(Qt.PenStyle.NoPen)
                rad = min(8.0, lb.rect.height() * 0.25)
                p.drawRoundedRect(lb.rect, rad, rad)
            if lb.kind == "action":  # contorno: distingue estrategia de probabilidad
                pen = QColor(theme.ACTION)
                pen.setAlphaF(s.opacity / 100)
                p.setPen(QPen(pen, 1.4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(lb.rect, 8, 8)
            if self.moving:
                p.setPen(QPen(QColor(theme.TEXT), 1, Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(lb.rect)
            p.setOpacity(s.opacity / 100)
            self._paint_lines(p, lb)
        p.end()

    def _paint_lines(self, p: QPainter, lb: Label) -> None:
        pad = lb.size * (0.0 if lb.kind == "pct" else 0.3)
        y = lb.rect.top() + pad
        for ln in lb.lines:
            f = self._font(ln, lb.size)
            fm = QFontMetricsF(f)
            w = fm.horizontalAdvance(ln.text)
            x = lb.rect.left() + lb.size * 0.6 if lb.kind == "detail" else (
                lb.rect.center().x() - w / 2)  # fmt: skip
            path = QPainterPath()
            path.addText(QPointF(x, y + fm.ascent()), f, ln.text)
            if lb.kind != "detail":  # contorno oscuro: legible sobre cualquier fondo
                halo = QColor(theme.INK)
                p.strokePath(path, QPen(halo, max(2.0, f.pixelSize() * 0.16),
                                        j=Qt.PenJoinStyle.RoundJoin))  # fmt: skip
            p.fillPath(path, QColor(ln.color))
            y += fm.height()

    # --- mover etiquetas -------------------------------------------------
    def mousePressEvent(self, e) -> None:
        pos = e.position()
        for lb in reversed(self.labels):
            if lb.rect.contains(pos):
                self._drag = (lb, pos)
                return

    def mouseMoveEvent(self, e) -> None:
        if self._drag is None or self._args is None:
            return
        lb, last = self._drag
        d = e.position() - last
        state, _, _, c = self._args
        key = f"{state.n_seats}:{lb.key}"
        off = self.settings.offsets.get(key, [0.0, 0.0])
        new = [off[0] + d.x() / c.width(), off[1] + d.y() / c.height()]
        self.settings.offsets[key] = [max(-1.0, min(1.0, v)) for v in new]
        lb.rect.translate(d)
        self._drag = (lb, e.position())
        self.update()

    def mouseReleaseEvent(self, _e) -> None:
        if self._drag is not None:
            self._drag = None
            self.offsets_changed.emit()
            self.rebuild()

    def follow(self, canvas: QWidget) -> None:
        """Copia la posición del lienzo (coordenadas lógicas: válido con cualquier DPI)."""
        top = canvas.mapToGlobal(QPoint(0, 0))
        self.setGeometry(top.x(), top.y(), canvas.width(), canvas.height())


def _area(r: QRectF) -> float:
    return r.width() * r.height() if r.isValid() else 0.0
