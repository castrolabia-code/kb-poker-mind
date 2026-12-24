"""Evaluador vectorizado de manos de Hold'em.

Dos niveles:

* `score_masks`: evaluador general (5 a 7 cartas) basado en operaciones de bits.
* `rank7`: evaluador rápido para exactamente 7 cartas. Cada carta aporta una clave
  de 32 bits (23 de rango + 9 de palo) cuya SUMA identifica de forma única el
  multiconjunto de rangos y el posible color. La tabla se construye al primer uso
  a partir de `score_masks`, de modo que ambos niveles no pueden divergir.

Mayor puntuación = mejor mano. Las puntuaciones de ambos niveles son comparables:
`rank7` devuelve índices densos (uint16) que conservan el orden y los empates.
"""

from __future__ import annotations

import itertools
import threading
from collections.abc import Sequence

import numpy as np

CATEGORIES = (
    "Carta alta",
    "Pareja",
    "Doble pareja",
    "Trío",
    "Escalera",
    "Color",
    "Full",
    "Póker",
    "Escalera de color",
)

# Bit de cada carta en una máscara de 64 bits: un carril de 16 bits por palo.
CARD_MASKS = np.array([1 << (16 * (c & 3) + (c >> 2)) for c in range(52)], dtype=np.uint64)

_RANK_KEYS = (
    0, 1, 5, 22, 98, 453, 2031, 8698, 22854, 83661, 262349, 636345, 1479181,
)  # fmt: skip
_SUIT_KEYS = (0, 1, 29, 37)
_MAX_KEY = 4 * _RANK_KEYS[12] + 3 * _RANK_KEYS[11]
CARD_KEYS = np.array(
    [(_RANK_KEYS[c >> 2] << 9) | _SUIT_KEYS[c & 3] for c in range(52)], dtype=np.uint32
)


def _build_bit_tables() -> tuple[np.ndarray, ...]:
    n = 1 << 13
    pop = np.zeros(n, np.uint8)
    straight = np.zeros(n, np.uint8)  # rango de la carta alta + 1; 0 = no hay
    tops = np.zeros((6, n), np.uint32)  # tops[k]: k rangos más altos empaquetados
    top_bit = np.zeros(n, np.uint16)
    wheel = 0b1000000001111
    for m in range(1, n):
        bits = [r for r in range(12, -1, -1) if m >> r & 1]
        pop[m] = len(bits)
        top_bit[m] = 1 << bits[0]
        for k in range(1, 6):
            v = 0
            for r in (bits + [0] * 5)[:k]:
                v = v << 4 | r
            tops[k, m] = v
        for hi in range(12, 3, -1):
            if (m >> (hi - 4)) & 0b11111 == 0b11111:
                straight[m] = hi + 1
                break
        else:
            if m & wheel == wheel:
                straight[m] = 4
    return pop, straight, tops, top_bit


_POP, _STRAIGHT, _TOPS, _TOP_BIT = _build_bit_tables()


def hand_mask(cards: Sequence[int]) -> int:
    m = 0
    for c in cards:
        m |= int(CARD_MASKS[c])
    return m


def score_masks(masks: np.ndarray) -> np.ndarray:
    """Puntuación uint32 (categoría << 20 | desempates) de manos de 5 a 7 cartas."""
    masks = np.asarray(masks, dtype=np.uint64)
    s = [((masks >> np.uint64(16 * i)) & np.uint64(0x1FFF)).astype(np.intp) for i in range(4)]
    any_ = s[0] | s[1] | s[2] | s[3]
    a, b = s[0] & s[1], s[2] & s[3]
    oa, ob = s[0] | s[1], s[2] | s[3]
    pairs = a | b | (oa & ob)
    trips = (a & ob) | (b & oa)
    quads = a & b

    score = _TOPS[5][any_]

    def put(cond: np.ndarray, cat: int, detail: np.ndarray) -> None:
        nonlocal score
        score = np.where(cond, (cat << 20) + detail.astype(np.uint32), score)

    p1 = _TOP_BIT[pairs].astype(np.intp)
    r1 = _TOPS[1][pairs]
    put(pairs > 0, 1, (r1 << 12) | _TOPS[3][any_ & ~p1])
    p2 = _TOP_BIT[pairs & ~p1].astype(np.intp)
    put(_POP[pairs] >= 2, 2, (_TOPS[2][pairs] << 4) | _TOPS[1][any_ & ~p1 & ~p2])
    t1 = _TOP_BIT[trips].astype(np.intp)
    put(trips > 0, 3, (_TOPS[1][trips] << 8) | _TOPS[2][any_ & ~t1])
    st = _STRAIGHT[any_]
    put(st > 0, 4, st)
    flush = np.zeros_like(any_)
    for lane in s:
        flush = np.where(_POP[lane] >= 5, lane, flush)
    put(flush > 0, 5, _TOPS[5][flush])
    rest = pairs & ~t1
    put((trips > 0) & (rest > 0), 6, (_TOPS[1][trips] << 4) | _TOPS[1][rest])
    q1 = _TOP_BIT[quads].astype(np.intp)
    put(quads > 0, 7, (_TOPS[1][quads] << 4) | _TOPS[1][any_ & ~q1])
    sf = _STRAIGHT[flush]
    put(sf > 0, 8, sf)
    return score


def score(cards: Sequence[int]) -> int:
    if not 5 <= len(cards) <= 7:
        raise ValueError("Se requieren entre 5 y 7 cartas")
    return int(score_masks(np.array([hand_mask(cards)], np.uint64))[0])


def category(score_value: int) -> str:
    return CATEGORIES[score_value >> 20]


class _Tables:
    __slots__ = ("ranks", "flush", "flush_suit", "levels")


_tables: _Tables | None = None
_lock = threading.Lock()


def _get_tables() -> _Tables:
    global _tables
    if _tables is not None:
        return _tables
    with _lock:
        if _tables is not None:
            return _tables
        keys, masks = [], []
        # Todos los multiconjuntos de 7 rangos con como máximo 4 repeticiones. Los
        # palos se reparten de forma que nunca aparezca un color (máx. 4 por palo).
        for combo in itertools.combinations_with_replacement(range(13), 7):
            if any(combo[i] == combo[i + 4] for i in range(3)):
                continue
            suits = [0, 0, 0, 0]
            for r in combo:
                free = [i for i in range(4) if not suits[i] >> r & 1]
                best = min(free, key=lambda i: suits[i].bit_count())
                suits[best] |= 1 << r
            keys.append(sum(_RANK_KEYS[r] for r in combo))
            masks.append(sum(m << (16 * i) for i, m in enumerate(suits)))
        keys_a = np.array(keys, np.int64)
        scores = score_masks(np.array(masks, np.uint64))
        fm = np.arange(1 << 13)
        fm = fm[_POP[fm] >= 5]
        fscores = score_masks(fm.astype(np.uint64))
        levels = np.unique(np.concatenate([scores, fscores]))
        t = _Tables()
        t.levels = levels
        t.ranks = np.zeros(_MAX_KEY + 1, np.uint16)
        t.ranks[keys_a] = np.searchsorted(levels, scores)
        t.flush = np.zeros(1 << 13, np.uint16)
        t.flush[fm] = np.searchsorted(levels, fscores)
        t.flush_suit = np.full(512, -1, np.int8)
        for counts in itertools.product(range(8), repeat=4):
            if sum(counts) == 7 and max(counts) >= 5:
                k = sum(n * _SUIT_KEYS[i] for i, n in enumerate(counts))
                t.flush_suit[k] = counts.index(max(counts))
        _tables = t
        return t


def rank7(keys: np.ndarray, masks: np.ndarray) -> np.ndarray:
    """Rango denso (uint16) de manos de 7 cartas.

    `keys` = suma de CARD_KEYS y `masks` = suma (OR) de CARD_MASKS de las 7 cartas.
    """
    t = _get_tables()
    # mode="clip": quien llama puede incluir manos imposibles (carta repetida) que
    # descarta después con su propia máscara; no deben desbordar la tabla.
    out = t.ranks.take(keys >> np.uint32(9), mode="clip")
    suit = t.flush_suit[keys & np.uint32(511)]
    idx = np.nonzero(suit >= 0)
    if idx[0].size:
        lane = (masks[idx] >> (suit[idx].astype(np.uint64) * np.uint64(16))) & np.uint64(0x1FFF)
        out[idx] = t.flush[lane.astype(np.intp)]
    return out


def rank7_level_to_score(level: int) -> int:
    return int(_get_tables().levels[level])
