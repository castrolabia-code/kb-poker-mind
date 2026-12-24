"""Rangos de manos: 1326 combinaciones con peso entre 0 y 1."""

from __future__ import annotations

import functools
import re
from collections.abc import Iterable
from importlib import resources

import numpy as np

from kbpoker.core.cards import RANKS
from kbpoker.core.evaluator import CARD_KEYS, CARD_MASKS

# Combinaciones ordenadas (a > b)
COMBOS = np.array([(a, b) for a in range(52) for b in range(a)], dtype=np.int64)
COMBO_MASKS = CARD_MASKS[COMBOS].sum(axis=1, dtype=np.uint64)
COMBO_KEYS = CARD_KEYS[COMBOS].sum(axis=1, dtype=np.uint32)
N_COMBOS = len(COMBOS)

# Clase preflop (13x13): fila<columna invertidas -> suited por encima de la diagonal.
_hi, _lo = COMBOS[:, 0] >> 2, COMBOS[:, 1] >> 2
_suited = (COMBOS[:, 0] & 3) == (COMBOS[:, 1] & 3)
# índice = alta*13+baja si suited o pareja; baja*13+alta si offsuit
COMBO_CLASS = np.where(_suited | (_hi == _lo), _hi * 13 + _lo, _lo * 13 + _hi)


def combo_index(a: int, b: int) -> int:
    if a < b:
        a, b = b, a
    return a * (a - 1) // 2 + b


def class_name(idx: int) -> str:
    r, c = divmod(int(idx), 13)
    if r == c:
        return RANKS[r] * 2
    return f"{RANKS[r]}{RANKS[c]}s" if r > c else f"{RANKS[c]}{RANKS[r]}o"


def class_index(name: str) -> int:
    a, b = RANKS.index(name[0].upper()), RANKS.index(name[1].upper())
    hi, lo = max(a, b), min(a, b)
    if hi == lo:
        return hi * 14
    if len(name) != 3:
        raise ValueError(f"Falta 's' u 'o' en {name!r}")
    return hi * 13 + lo if name[2].lower() == "s" else lo * 13 + hi


def hand_class(cards: Iterable[int]) -> str:
    a, b = cards
    return class_name(COMBO_CLASS[combo_index(a, b)])


CLASS_COMBOS = np.bincount(COMBO_CLASS, minlength=169)

_TOKEN = re.compile(
    r"^([2-9TJQKA])([2-9TJQKA])([so]?)(\+|-([2-9TJQKA])([2-9TJQKA])([so]?))?(?::([01]?\.?\d+))?$",
    re.I,
)


class RangeError(ValueError):
    pass


def _expand(tok: str) -> tuple[list[int], float]:
    m = _TOKEN.match(tok)
    if not m:
        raise RangeError(f"Rango no reconocido: {tok!r}")
    a, b = RANKS.index(m[1].upper()), RANKS.index(m[2].upper())
    hi, lo = max(a, b), min(a, b)
    kinds = [m[3].lower()] if m[3] else (["s", "o"] if hi != lo else [""])
    if hi == lo and m[3]:
        raise RangeError(f"Una pareja no puede ser suited/offsuit: {tok!r}")
    weight = float(m[8]) if m[8] else 1.0
    if weight > 1:
        raise RangeError(f"Peso fuera de 0–1: {tok!r}")
    if m[4] == "+":
        pairs = [(r, r) for r in range(hi, 13)] if hi == lo else [(hi, r) for r in range(lo, hi)]
    elif m[4]:
        c, d = RANKS.index(m[5].upper()), RANKS.index(m[6].upper())
        h2, l2 = max(c, d), min(c, d)
        if (m[7] or "").lower() != m[3].lower():
            raise RangeError(f"Intervalo incoherente: {tok!r}")
        if hi == lo and h2 == l2:
            pairs = [(r, r) for r in range(min(hi, h2), max(hi, h2) + 1)]
        elif hi == h2 and hi != lo and h2 != l2:
            pairs = [(hi, r) for r in range(min(lo, l2), max(lo, l2) + 1)]
        else:
            raise RangeError(f"Intervalo no admitido: {tok!r}")
    else:
        pairs = [(hi, lo)]
    out = [class_index(RANKS[h] + RANKS[x] + k) for h, x in pairs for k in kinds]
    return out, weight


def parse_range(text: str) -> np.ndarray:
    """'22+, ATs+, KQo, T9s-T6s, AKo:0.5', '15%' o 'random' → pesos (1326,)."""
    t = text.strip()
    if not t:
        raise RangeError("Rango vacío")
    if t.lower() in ("random", "any", "*", "cualquiera", "100%"):
        return np.ones(N_COMBOS)
    weights = np.zeros(169)
    for tok in re.split(r"[,\s]+", t):
        if not tok:
            continue
        if tok.endswith("%"):
            try:
                pct = float(tok[:-1])
            except ValueError:
                raise RangeError(f"Porcentaje no reconocido: {tok!r}") from None
            if not 0 < pct <= 100:
                raise RangeError(f"Porcentaje fuera de rango: {tok!r}")
            weights = np.maximum(weights, class_weights_top(pct / 100))
            continue
        idx, w = _expand(tok)
        weights[idx] = w
    return weights[COMBO_CLASS]


@functools.lru_cache(maxsize=1)
def preflop_tables() -> dict[str, np.ndarray]:
    path = resources.files("kbpoker") / "data" / "preflop.npz"
    with path.open("rb") as fh, np.load(fh) as z:
        return {k: z[k] for k in z.files}


def class_order() -> np.ndarray:
    """Clases de mejor a peor según la fuerza preflop precalculada."""
    return np.argsort(-preflop_tables()["strength"], kind="stable")


@functools.lru_cache(maxsize=1)
def class_percentile() -> np.ndarray:
    """Percentil de cada clase: 0 = la mejor mano, 1 = la peor (punto medio)."""
    order = class_order()
    sizes = CLASS_COMBOS[order] / N_COMBOS
    mid = np.cumsum(sizes) - sizes / 2
    out = np.empty(169)
    out[order] = mid
    return out


def class_weights_top(fraction: float) -> np.ndarray:
    """Pesos por clase del mejor `fraction` de las manos (última clase fraccionada)."""
    order = class_order()
    left = fraction * N_COMBOS
    w = np.zeros(169)
    for c in order:
        if left <= 0:
            break
        w[c] = min(1.0, left / CLASS_COMBOS[c])
        left -= CLASS_COMBOS[c]
    return w


def top_range(hi: float, lo: float = 0.0) -> np.ndarray:
    """Manos entre los percentiles `lo` y `hi` (p. ej. 0.05–0.20)."""
    return (class_weights_top(hi) - class_weights_top(lo)).clip(0, 1)[COMBO_CLASS]


def remove_cards(weights: np.ndarray, dead: Iterable[int]) -> np.ndarray:
    m = np.uint64(0)
    for c in dead:
        m |= CARD_MASKS[c]
    return np.where(COMBO_MASKS & m, 0.0, weights)


def single(cards: Iterable[int]) -> np.ndarray:
    w = np.zeros(N_COMBOS)
    w[combo_index(*cards)] = 1.0
    return w


def fraction(weights: np.ndarray) -> float:
    return float(weights.sum() / N_COMBOS)
