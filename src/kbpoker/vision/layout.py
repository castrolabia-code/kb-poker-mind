"""Geometría de la mesa en coordenadas 0–1 del fotograma.

La misma disposición sirve para leer imágenes, para dibujar la mesa de un
historial y para anclar los porcentajes de la capa.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

Rect = tuple[float, float, float, float]  # x, y, ancho, alto

ASPECT = 1.45  # relación de aspecto de referencia
CARD_W = 0.050
CARD_H = CARD_W * 1.40 * ASPECT
BOARD_STEP = 0.058
SEAT_PARTS = ("card0", "card1", "stack", "bet", "button")


def names(n_seats: int) -> list[str]:
    out = [f"board{i}" for i in range(5)] + ["pot"]
    return out + [f"seat{s}.{part}" for s in range(n_seats) for part in SEAT_PARTS]


def default_layout(n_seats: int) -> dict[str, Rect]:
    """Puesto 0 = usuario, abajo en el centro; el resto en sentido horario."""
    if not 2 <= n_seats <= 9:
        raise ValueError("Se admiten hasta 9 jugadores")
    out: dict[str, Rect] = {}
    cx, cy = 0.5, 0.485
    x0 = cx - (4 * BOARD_STEP + CARD_W) / 2
    for i in range(5):
        out[f"board{i}"] = (x0 + i * BOARD_STEP, cy - CARD_H / 2, CARD_W, CARD_H)
    out["pot"] = (cx - 0.09, cy - CARD_H / 2 - 0.055, 0.18, 0.040)
    for s in range(n_seats):
        a = math.pi / 2 + s * 2 * math.pi / n_seats
        px, py = cx + 0.415 * math.cos(a), cy + 0.365 * math.sin(a)
        top = py - CARD_H / 2 - 0.015
        out[f"seat{s}.card0"] = (px - CARD_W - 0.002, top, CARD_W, CARD_H)
        out[f"seat{s}.card1"] = (px + 0.002, top, CARD_W, CARD_H)
        out[f"seat{s}.stack"] = (px - 0.055, top + CARD_H + 0.006, 0.11, 0.038)
        reach = 0.61 + 0.18 * abs(math.sin(a))
        bx, by = cx + 0.415 * reach * math.cos(a), cy + 0.365 * 0.52 * math.sin(a)
        if s == 0:  # junto a las cartas propias: el centro queda para la recomendación
            bx, by = cx + 0.125, top + 0.012
        out[f"seat{s}.bet"] = (bx - 0.05, by - 0.018, 0.10, 0.036)
        dx, dy = -math.sin(a) * 0.105, math.cos(a) * 0.10
        kx, ky = cx + 0.415 * 0.76 * math.cos(a) + dx, cy + 0.365 * 0.74 * math.sin(a) + dy
        out[f"seat{s}.button"] = (kx - 0.022, ky - 0.032, 0.044, 0.064)
    return out


@dataclass(frozen=True)
class Transform:
    sx: float = 1.0
    sy: float = 1.0
    dx: float = 0.0
    dy: float = 0.0

    def rect(self, r: Rect) -> Rect:
        return (r[0] * self.sx + self.dx, r[1] * self.sy + self.dy, r[2] * self.sx, r[3] * self.sy)

    def apply(self, layout: dict[str, Rect]) -> dict[str, Rect]:
        return {k: self.rect(r) for k, r in layout.items()}


def to_pixels(r: Rect, width: int, height: int) -> tuple[int, int, int, int]:
    """(x0, y0, x1, y1) recortado a la imagen."""
    x0, y0 = round(r[0] * width), round(r[1] * height)
    x1, y1 = round((r[0] + r[2]) * width), round((r[1] + r[3]) * height)
    return max(0, x0), max(0, y0), min(width, x1), min(height, y1)


def crop(img, r: Rect):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = to_pixels(r, w, h)
    return img[y0:y1, x0:x1]


def validate(layout: object, n_seats: int) -> dict[str, Rect] | None:
    """Comprueba una calibración leída de disco; None si no es utilizable."""
    if not isinstance(layout, dict) or set(layout) != set(names(n_seats)):
        return None
    out: dict[str, Rect] = {}
    for k, r in layout.items():
        if not isinstance(r, (list, tuple)) or len(r) != 4:
            return None
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in r):
            return None
        if r[2] <= 0 or r[3] <= 0:
            return None
        out[k] = (float(r[0]), float(r[1]), float(r[2]), float(r[3]))
    return out
