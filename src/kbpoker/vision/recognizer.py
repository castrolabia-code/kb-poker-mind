"""De un fotograma a un `TableState`, con confianza por dato y lista de dudas."""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from kbpoker.core.cards import card_str
from kbpoker.core.state import Player, TableState

from .cards import CardRead, GlyphClassifier, normalize_glyph, read_card, segment
from .layout import ASPECT, BOARD_STEP, CARD_W, Rect, Transform, crop, default_layout, to_pixels
from .ocr import Ocr, OcrUnavailable

MIN_CONF = 0.6  # por debajo, un importe se trata como desconocido


@dataclass
class Reading:
    name: str
    value: object
    confidence: float
    text: str = ""


@dataclass
class Recognition:
    state: TableState
    readings: dict[str, Reading] = field(default_factory=dict)
    critical: list[str] = field(default_factory=list)  # impiden calcular
    warnings: list[str] = field(default_factory=list)  # limitan la recomendación
    cards: dict[str, CardRead] = field(default_factory=dict)

    @property
    def confidence(self) -> float:
        c = [r.confidence for r in self.readings.values() if r.value is not None]
        return min(c) if c else 0.0


# ---------------------------------------------------------------- calibración
def find_cards(img: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Rectángulos con proporción de carta y cara uniforme."""
    H, W = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    masks = [
        ((hsv[..., 2] > 185) & (hsv[..., 1] < 45)).astype(np.uint8) * 255,
        cv2.dilate(cv2.Canny(gray, 40, 120), np.ones((3, 3), np.uint8)),
    ]
    out: list[tuple[int, int, int, int]] = []
    for m in masks:
        cs, _ = cv2.findContours(m, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in cs:
            x, y, w, h = cv2.boundingRect(c)
            if not (0.02 * W < w < 0.16 * W and 0.55 < w / h < 0.86):
                continue
            if cv2.contourArea(c) < 0.75 * w * h:
                continue
            if any(abs(x - a) + abs(y - b) < 0.35 * w for a, b, _, _ in out):
                continue
            out.append((x, y, w, h))
    return out


def auto_calibrate(img: np.ndarray, clf: GlyphClassifier) -> Transform | None:
    """Localiza la fila de cartas comunitarias y deduce escala y posición.

    Requiere al menos tres cartas comunitarias visibles; si no, devuelve None y la
    calibración queda en manos del usuario.
    """
    H, W = img.shape[:2]
    boxes = sorted(find_cards(img))
    best: list[tuple[int, int, int, int]] = []
    for i, a in enumerate(boxes):
        row = [a]
        for b in boxes[i + 1 :]:
            p = row[-1]
            gap = b[0] - (p[0] + p[2])
            level = abs(b[1] - a[1]) < 0.08 * a[3] and abs(b[3] - a[3]) < 0.1 * a[3]
            if level and -0.05 * a[2] <= gap <= 0.6 * a[2]:
                row.append(b)
        if len(row) > len(best) and len(row) <= 5:
            best = row
    if len(best) < 3:
        return None
    reads = [read_card(img[y : y + h, x : x + w], clf) for x, y, w, h in best]
    if sum(r.face for r in reads) < 3:
        return None
    w = float(np.median([b[2] for b in best]))
    h = float(np.median([b[3] for b in best]))
    step = float(np.median(np.diff([b[0] for b in best])))
    ref = default_layout(6)["board0"]
    # Con el paso entre cartas se fija la escala; el tamaño real corrige la carta.
    sx = step / W / BOARD_STEP
    sy = h / H / ref[3]
    if not (0.3 < sx < 2.5 and 0.3 < sy < 2.5) or not 0.75 < (w / W) / (CARD_W * sx) < 1.25:
        return None
    return Transform(sx, sy, best[0][0] / W - ref[0] * sx, best[0][1] / H - ref[1] * sy)


# ------------------------------------------------------------- reconocimiento
def _ring_color(img: np.ndarray, r: Rect) -> np.ndarray:
    H, W = img.shape[:2]
    x0, y0, x1, y1 = to_pixels(r, W, H)
    m = max(3, (x1 - x0) // 8)
    X0, Y0, X1, Y1 = max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m)
    parts = [img[Y0:y0, X0:X1], img[y1:Y1, X0:X1], img[y0:y1, X0:x0], img[y0:y1, x1:X1]]
    px = np.concatenate([p.reshape(-1, 3) for p in parts if p.size] or [np.zeros((1, 3))])
    return np.median(px, axis=0)


def _occupied(img: np.ndarray, r: Rect) -> float:
    """Fracción del recorte cuyo color difiere del fondo que lo rodea."""
    c = crop(img, r)
    if c.size == 0:
        return 0.0
    d = np.abs(c.astype(np.float32) - _ring_color(img, r)).max(axis=2)
    return float((d > 28).mean())


class Recognizer:
    def __init__(self, clf: GlyphClassifier | None = None, ocr: Ocr | None = None) -> None:
        self.clf = clf or GlyphClassifier()
        self.ocr = ocr or Ocr()

    def release(self) -> None:
        self.ocr.release()

    def _button_score(self, img: np.ndarray, r: Rect) -> float:
        """Disco claro con una «D» dentro."""
        c = crop(img, r)
        if c.size == 0 or min(c.shape[:2]) < 10:
            return 0.0
        k = 96 / c.shape[0]
        c = cv2.resize(c, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
        v = cv2.cvtColor(c, cv2.COLOR_BGR2HSV)[..., 2]
        if int(v.max()) - int(np.median(v)) < 40 and v.std() < 20:
            return 0.0
        thr, m = cv2.threshold(v, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        best = 0.0
        for q in cs:
            area = cv2.contourArea(q)
            (x, y), rad = cv2.minEnclosingCircle(q)
            if rad < 14 or area < 0.72 * np.pi * rad * rad:
                continue
            s = rad * 0.66
            y0, y1, x0, x1 = int(y - s), int(y + s), int(x - s), int(x + s)
            if min(y0, x0) < 0:
                continue
            ink, _, _ = segment(c[y0:y1, x0:x1])
            n, _, st, _ = cv2.connectedComponentsWithStats(ink)
            for gx, gy, gw, gh, ga in st[1:n]:
                if gh < 0.35 * ink.shape[0] or ga < 25:
                    continue
                sc = self.clf.scores("rank", normalize_glyph(ink[gy : gy + gh, gx : gx + gw]))
                d = sc.pop("D")
                if d > max(sc.values()) - 0.02:
                    best = max(best, float(np.clip((d - 0.6) / 0.25, 0, 1)))
        return best

    def recognize(
        self,
        img: np.ndarray,
        layout: dict[str, Rect],
        n_seats: int,
        big_blind: float | None = None,
        small_blind: float | None = None,
        pot_includes_bets: bool = True,
    ) -> Recognition:
        """`big_blind` None = desconocida (salvo que los importes estén en BB)."""
        rd: dict[str, Reading] = {}
        critical: list[str] = []
        warnings: list[str] = []
        reads: dict[str, CardRead] = {}

        # --- cartas comunitarias
        board: list[int] = []
        gap = False
        for i in range(5):
            name = f"board{i}"
            occ = _occupied(img, layout[name])
            if occ < 0.35:
                gap = True
                continue
            r = reads[name] = read_card(crop(img, layout[name]), self.clf)
            rd[name] = Reading(name, r.card, r.confidence)
            if r.card is None:
                critical.append(f"Carta comunitaria {i + 1} ilegible.")
            elif gap:
                critical.append("Hay un hueco entre las cartas comunitarias.")
            else:
                board.append(r.card)

        # --- asientos
        players: list[Player] = []
        in_bb: list[bool] = []
        unknown_bet = False
        ocr_ok = True

        def read_amount(name: str) -> tuple[float | None, bool, bool]:
            """(valor, había algo escrito, all-in)."""
            nonlocal ocr_ok
            if not ocr_ok:
                return None, True, False
            try:
                a, conf, text = self.ocr.amount(crop(img, layout[name]))
            except OcrUnavailable as exc:
                ocr_ok = False
                warnings.append(str(exc))
                return None, True, False
            if not text:
                return None, False, False
            ok = a.value is not None and conf >= MIN_CONF
            rd[name] = Reading(name, a.value if ok else None, conf, text)
            if ok and not a.all_in:
                in_bb.append(a.in_bb)
            return (a.value if ok else None), True, a.all_in and ok

        for s in range(n_seats):
            p = Player(seat=s + 1, name="Tú" if s == 0 else f"J{s + 1}")
            c0 = reads[f"seat{s}.card0"] = read_card(crop(img, layout[f"seat{s}.card0"]), self.clf)
            c1 = reads[f"seat{s}.card1"] = read_card(crop(img, layout[f"seat{s}.card1"]), self.clf)
            occ = min(_occupied(img, layout[f"seat{s}.card{i}"]) for i in (0, 1))
            stack, stack_text, all_in = read_amount(f"seat{s}.stack")
            # Un reverso con dibujo puede parecer un símbolo. En rivales se exige evidencia
            # clara: ante la duda la mano se trata como oculta, nunca como conocida.
            strong = all(c.rank_conf >= 0.5 and c.suit_conf >= 0.3 for c in (c0, c1))
            if c0.face and c1.face and (s == 0 or strong):
                for i, c in enumerate((c0, c1)):
                    rd[f"seat{s}.card{i}"] = Reading(f"seat{s}.card{i}", c.card, c.confidence)
                if c0.card is not None and c1.card is not None:
                    p.cards = (c0.card, c1.card)
                    p.revealed = s != 0
                else:
                    who = "tus cartas" if s == 0 else f"las cartas del asiento {s + 1}"
                    critical.append(f"No se pueden leer {who}.")
            elif occ > 0.5:  # reverso visible: sigue en la mano con cartas desconocidas
                rd[f"seat{s}.active"] = Reading(f"seat{s}.active", True, min(1.0, occ))
                if s == 0:
                    critical.append("No se pueden leer tus cartas.")
            elif stack_text:
                p.folded = True
            else:
                p.empty = True
            p.stack = 0.0 if all_in else stack
            if p.in_hand and stack is None and not all_in:
                warnings.append(f"Fichas del asiento {s + 1} no reconocidas.")
            if not p.empty:
                bet, bet_text, _ = read_amount(f"seat{s}.bet")
                if bet is not None:
                    p.bet = p.committed = bet
                elif bet_text:
                    unknown_bet = True
                    warnings.append(f"Apuesta del asiento {s + 1} no reconocida.")
            players.append(p)

        # --- dealer
        scores = [self._button_score(img, layout[f"seat{s}.button"]) for s in range(n_seats)]
        b = int(np.argmax(scores))
        button = b + 1
        if scores[b] >= 0.4 and not players[b].empty:
            rd["button"] = Reading("button", button, scores[b])
        else:
            warnings.append("Botón de dealer no localizado: posiciones sin confirmar.")
            button = next((p.seat for p in reversed(players) if not p.empty), 1)

        # --- bote
        pot, _, _ = read_amount("pot")
        bets = sum(p.bet for p in players)
        collected: float | None = None
        if pot is None:
            warnings.append("Bote no reconocido.")
        elif unknown_bet:
            warnings.append("Bote sin desglosar por una apuesta ilegible.")
        else:
            collected = pot - bets if pot_includes_bets else pot
            if collected < -0.01:
                warnings.append("El bote es menor que las apuestas visibles.")
                collected = None

        if in_bb and any(in_bb) != all(in_bb):
            warnings.append("Se mezclan importes en BB y en fichas.")
            collected = None
        bb_known = big_blind is not None
        if in_bb and all(in_bb):
            big_blind, small_blind, bb_known = 1.0, 0.5, True
        if not bb_known:
            warnings.append("Ciega grande desconocida: indícala en la corrección manual.")
        bb = big_blind or 1.0
        state = TableState(
            n_seats=n_seats, players=players, button=button, big_blind=bb,
            small_blind=small_blind or bb / 2, hero=1, to_act=1, collected=collected,
            min_raise=max(bb, max((p.bet for p in players), default=0.0)),
            bb_known=bb_known, positions_known="button" in rd,
        )  # fmt: skip
        state.board = board
        if players[0].folded or players[0].empty:
            state.to_act = None
        critical += [p for p in state.problems() if p not in critical]
        if critical and any("ilegible" in c for c in critical):
            critical = [c for c in critical if not c.startswith("Hay ")]
        return Recognition(state, rd, critical, warnings, reads)


def describe(rec: Recognition) -> str:
    s = rec.state
    parts = [f"Mesa {' '.join(card_str(c) for c in s.board) or '—'}"]
    for p in s.players:
        if not p.empty:
            cards = " ".join(card_str(c) for c in p.cards) if p.cards else "??"
            parts.append(f"{p.seat}: {'retirado' if p.folded else cards} {p.stack} ({p.bet})")
    return " | ".join(parts)


__all__ = ["ASPECT", "Recognition", "Recognizer", "auto_calibrate", "describe", "find_cards"]
