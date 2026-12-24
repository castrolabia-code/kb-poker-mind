"""Lectura de una carta boca arriba a partir de su recorte (BGR).

Rango y palo se clasifican por separado comparando el símbolo segmentado con
plantillas. El color solo restringe los palos posibles. Si la evidencia es débil
o contradictoria la carta se declara ilegible: nunca se adivina.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources

import cv2
import numpy as np

from kbpoker.core.cards import RANKS, SUITS

G = 32
ACCEPT = 0.5  # confianza mínima para aceptar una carta


def normalize_glyph(mask: np.ndarray) -> np.ndarray:
    """Encaja el símbolo en 32×32 conservando la proporción (uint8)."""
    h, w = mask.shape[:2]
    k = (G - 4) / max(h, w)
    nw, nh = max(1, round(w * k)), max(1, round(h * k))
    small = cv2.resize(mask, (nw, nh), interpolation=cv2.INTER_AREA)
    out = np.zeros((G, G), np.uint8)
    y, x = (G - nh) // 2, (G - nw) // 2
    out[y : y + nh, x : x + nw] = small
    return out


def _features(imgs: np.ndarray) -> np.ndarray:
    """Vectores centrados y unitarios de los símbolos suavizados."""
    f = np.stack([cv2.GaussianBlur(i, (0, 0), 1.3) for i in imgs]).astype(np.float32)
    f = f.reshape(len(imgs), -1)
    f -= f.mean(axis=1, keepdims=True)
    return f / np.maximum(np.linalg.norm(f, axis=1, keepdims=True), 1e-6)


def club_score(glyph: np.ndarray) -> float:
    """Forma de ♣ (positivo, ~+1) frente a ♠ (negativo, ~-1).

    Combina la anchura de la punta, los huecos entre lóbulos y el cuello. Los pesos salen
    de un discriminante lineal sobre ~25 familias, validado dejando fuera cada una.
    """
    m = (glyph > 110).astype(np.uint8)
    widths = m.sum(axis=1)
    rows = np.nonzero(widths)[0]
    if len(rows) < 8:
        return 0.0
    top, n, wide = rows[0], len(rows), widths.max()
    tip = widths[top + 1 : top + 1 + max(2, round(n * 0.13))].mean() / wide
    span = widths[top : rows[-1] + 1]
    neck = span[round(n * 0.25) : round(n * 0.33) + 1].mean() / wide
    upper = m[top : top + round(n * 0.62)]
    ys, xs = np.nonzero(upper)
    hull = cv2.convexHull(np.stack([xs, ys], axis=1).astype(np.int32))
    full = cv2.fillConvexPoly(np.zeros_like(upper), hull, 1)
    solid = upper.sum() / full.sum()
    return float(7.51 * tip - 0.78 * solid - 3.40 * neck + 0.253)


@dataclass
class Glyph:
    image: np.ndarray  # 32×32
    box: tuple[int, int, int, int]
    color: str


@dataclass
class CardRead:
    card: int | None
    confidence: float
    rank: str | None = None
    suit: str | None = None
    rank_conf: float = 0.0
    suit_conf: float = 0.0
    glyphs: dict[str, Glyph] = field(default_factory=dict)
    face: bool = False  # hay una carta boca arriba aunque no se haya podido leer


class GlyphClassifier:
    def __init__(self, learned: dict[str, np.ndarray] | None = None) -> None:
        path = resources.files("kbpoker") / "data" / "glyphs.npz"
        with path.open("rb") as fh, np.load(fh) as z:
            self._f = {k: _features(z[f"{k}_imgs"]) for k in ("rank", "suit")}
            self._l = {k: z[f"{k}_labels"] for k in ("rank", "suit")}
        self.learned: dict[str, list[np.ndarray]] = {}
        for key, imgs in (learned or {}).items():
            for im in imgs:
                self.learn(key[:4], key[5:], im)

    def learn(self, kind: str, label: str, image: np.ndarray) -> None:
        """Añade el símbolo de una carta corregida por el usuario."""
        valid = RANKS if kind == "rank" else SUITS
        if kind not in ("rank", "suit") or label not in valid or image.shape != (G, G):
            raise ValueError("Plantilla no válida")
        self._f[kind] = np.vstack([self._f[kind], _features(image[None])])
        self._l[kind] = np.append(self._l[kind], label)
        key = f"{kind}_{label}"
        self.learned[key] = [*self.learned.get(key, []), image][-6:]

    def export(self) -> dict[str, np.ndarray]:
        return {k: np.stack(v) for k, v in self.learned.items()}

    def scores(self, kind: str, image: np.ndarray) -> dict[str, float]:
        sims = self._f[kind] @ _features(image[None])[0]
        labels = self._l[kind]
        return {str(k): float(sims[labels == k].max()) for k in np.unique(labels)}

    def classify(
        self, kind: str, image: np.ndarray, allowed: str | None = None
    ) -> tuple[str, float]:
        sc = self.scores(kind, image)
        if kind == "rank":
            sc.pop("D", None)
        full_best = max(sc, key=lambda k: sc[k])
        pool = {k: v for k, v in sc.items() if allowed is None or k in allowed}
        ordered = sorted(pool.items(), key=lambda kv: -kv[1])
        best, s1 = ordered[0]
        s2 = ordered[1][1] if len(ordered) > 1 else 0.0
        conf = float(np.clip((s1 - 0.62) / 0.23, 0, 1) * np.clip((s1 - s2) / 0.07, 0, 1))
        if kind == "suit" and {best, ordered[1][0] if len(ordered) > 1 else ""} == {"s", "c"}:
            # ♠ y ♣ se parecen en conjunto: decide la forma, salvo que las plantillas la
            # contradigan con claridad.
            z = club_score(image)
            shape = "c" if z > 0 else "s"
            against = max(0.0, s1 - sc[shape])
            geo = np.clip((s1 - 0.62) / 0.15, 0, 1) * np.clip(abs(z) / 0.5, 0, 1)
            geo = float(geo * np.clip(1 - against / 0.06, 0, 1))
            conf = max(conf, geo) if shape == best else geo
            best, s1 = shape, sc[shape]
        if full_best != best and sc[full_best] - s1 > 0.08:  # la forma contradice al color
            conf *= 0.3
        return best, conf


def color_group(bgr: np.ndarray) -> str:
    """'red' | 'green' | 'blue' | 'black' | 'white' | 'other' del color mediano."""
    px = np.uint8([[np.clip(bgr, 0, 255)]])
    h, s, v = (int(x) for x in cv2.cvtColor(px, cv2.COLOR_BGR2HSV)[0, 0])
    chroma = s * v / 255
    if chroma < 45:
        return "white" if v > 170 else "black" if v < 120 else "other"
    if h <= 11 or h >= 168:
        return "red"
    if 35 <= h <= 88:
        return "green"
    if 92 <= h <= 132:
        return "blue"
    return "other"


ALLOWED = {"red": "hd", "black": "sc", "green": "c", "blue": "d"}


def _dominant(lab: np.ndarray) -> np.ndarray:
    q = (lab.reshape(-1, 3) >> 4).astype(np.int32)
    code = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    vals, counts = np.unique(code, return_counts=True)
    sel = code == vals[counts.argmax()]
    return np.median(lab.reshape(-1, 3)[sel], axis=0)


def segment(crop: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """(máscara de tinta, color de fondo BGR, fracción de fondo)."""
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
    bg = _dominant(lab)
    d = np.linalg.norm(lab.astype(np.float32) - bg.astype(np.float32), axis=2)
    thr, _ = cv2.threshold(d.clip(0, 255).astype(np.uint8), 0, 255, cv2.THRESH_OTSU)
    thr = float(np.clip(thr, 22, 70))
    ink = (d > thr).astype(np.uint8) * 255
    bg_bgr = cv2.cvtColor(np.uint8([[bg]]), cv2.COLOR_LAB2BGR)[0, 0]
    return ink, bg_bgr, float((d < 14).mean())


def _pick(ink: np.ndarray, soft: np.ndarray, boxes: list, crop: np.ndarray) -> Glyph:
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    region = ink[y0:y1, x0:x1]
    core = cv2.erode(region, np.ones((3, 3), np.uint8)) > 0
    if core.sum() < 12:
        core = region > 0
    col = np.median(crop[y0:y1, x0:x1][core], axis=0)
    return Glyph(normalize_glyph(soft[y0:y1, x0:x1]), (x0, y0, x1 - x0, y1 - y0), color_group(col))


def read_card(crop: np.ndarray, clf: GlyphClassifier) -> CardRead:
    if crop is None or min(crop.shape[:2]) < 14:
        return CardRead(None, 0.0)
    h0, w0 = crop.shape[:2]
    k = 170 / h0
    img = cv2.resize(crop, (max(24, round(w0 * k)), 170),
                     interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA)  # fmt: skip
    m = 5
    img = img[m:-m, m:-m]
    H, W = img.shape[:2]
    ink, bg, bg_frac = segment(img)
    bg_color = color_group(bg)
    if bg_frac < 0.35:
        return CardRead(None, 0.0)
    n, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    comps = []
    for x, y, w, h, area in stats[1:n]:
        touches = x == 0 or y == 0 or x + w == W or y + h == H
        if h < 0.12 * H or area < 0.004 * H * W or w > 0.9 * W:
            continue
        if touches and (h > 0.6 * H or w > 0.6 * W or area / (w * h) < 0.25):
            continue
        comps.append((int(x), int(y), int(w), int(h), int(area)))
    ranks = [c for c in comps if c[1] < 0.40 * H and c[3] >= 0.17 * H and c[0] < 0.6 * W]
    if not ranks:
        return CardRead(None, 0.0)
    first = min(ranks, key=lambda c: (c[0] + 0.5 * c[2]) / W + 1.5 * c[1] / H)
    group = [first]
    for c in comps:  # «10» son dos trazos de igual altura y contiguos
        if c is not first and abs(c[1] - first[1]) < 0.12 * first[3] + 2:
            same_h = abs(c[3] - first[3]) < 0.15 * first[3] + 2
            if same_h and abs((c[0]) - (first[0] + first[2])) < 0.35 * first[3]:
                group.append(c)
                break
    rank_g = _pick(ink, ink, group, img)
    rank, rank_conf = clf.classify("rank", rank_g.image)
    if len(group) == 2 and rank != "T":
        # El segundo trazo podría ser el palo situado al lado.
        g1 = _pick(ink, ink, [first], img)
        r1, c1 = clf.classify("rank", g1.image)
        if c1 >= rank_conf:
            rank_g, rank, rank_conf, group = g1, r1, c1, [first]

    tint = rank_g.color if rank_g.color not in ("white", "other") else bg_color
    allowed = ALLOWED.get(tint)
    best: tuple[str, float, Glyph] | None = None
    bx, by, bw, bh = rank_g.box
    for c in sorted((c for c in comps if c not in group), key=lambda c: -c[4]):
        if not 0.55 <= c[2] / c[3] <= 1.6 or c[4] / (c[2] * c[3]) < 0.38:
            continue
        if c[1] + c[3] / 2 < by + 0.2 * bh and c[0] < bx + bw:
            continue
        g = _pick(ink, ink, [c], img)
        own = ALLOWED.get(g.color if g.color not in ("white", "other") else bg_color, allowed)
        s, conf = clf.classify("suit", g.image, own)
        if best is None or conf > best[1]:
            best = (s, conf, g)
    read = CardRead(None, 0.0, rank, None, rank_conf, 0.0, {"rank": rank_g}, face=True)
    if best is not None:
        read.suit, read.suit_conf, read.glyphs["suit"] = best[0], best[1], best[2]
    elif allowed is not None and len(allowed) == 1:  # baraja de 4 colores sin palo visible
        read.suit, read.suit_conf = allowed, 0.7
    read.confidence = min(read.rank_conf, read.suit_conf)
    if read.suit and read.confidence >= ACCEPT:
        read.card = RANKS.index(rank) * 4 + SUITS.index(read.suit)
    # Sin evidencia mínima de rango no se afirma que sea una carta.
    read.face = rank_conf > 0.15 or read.suit_conf > 0.3
    return read
