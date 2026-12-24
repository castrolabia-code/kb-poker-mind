"""Métricas puntuales: pot odds, valor esperado, outs, proyectos y rake."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from kbpoker.core.evaluator import CARD_MASKS, CATEGORIES, hand_mask, score_masks


@dataclass(frozen=True)
class Rake:
    percent: float = 0.0  # 0.05 = 5 %
    cap: float = math.inf  # en fichas
    no_flop_no_drop: bool = True

    def take(self, pot: float, flop_seen: bool = True) -> float:
        if self.no_flop_no_drop and not flop_seen:
            return 0.0
        return min(max(pot, 0.0) * self.percent, self.cap)


def pot_odds(to_call: float, pot: float) -> float:
    """Equity mínima para igualar: a pagar / (bote actual + a pagar)."""
    if to_call < 0 or pot < 0:
        raise ValueError("Los importes no pueden ser negativos")
    return 0.0 if to_call == 0 else to_call / (pot + to_call)


def break_even_equity(to_call: float, pot: float, rake: Rake, flop_seen: bool = True) -> float:
    if to_call <= 0:
        return 0.0
    final = pot + to_call
    return min(1.0, to_call / (final - rake.take(final, flop_seen)))


def ev_call(equity: float, to_call: float, pot: float, rake: Rake = Rake(),
            flop_seen: bool = True) -> float:  # fmt: skip
    """EV respecto a retirarse (EV = 0) si no hubiese más apuestas."""
    final = pot + to_call
    return equity * (final - rake.take(final, flop_seen)) - to_call


def mdf(bet: float, pot: float) -> float:
    """Frecuencia mínima de defensa: pot / (pot + bet)."""
    return pot / (pot + bet) if bet > 0 else 1.0


@dataclass
class Draws:
    outs: tuple[int, ...]  # cartas que mejoran a la categoría superior
    by_category: dict[str, tuple[int, ...]]
    next_card: float  # probabilidad de mejorar con la siguiente carta
    by_river: float  # probabilidad de mejorar de aquí al river


def draws(hole: Sequence[int], board: Sequence[int]) -> Draws | None:
    """Outs de mejora real de la mano propia; None fuera de flop y turn.

    Un out debe subir la categoría de la mano Y no ser una mejora que comparte
    toda la mesa (p. ej. que se doble una carta comunitaria).
    """
    if len(board) not in (3, 4):
        return None
    deck = [c for c in range(52) if c not in {*hole, *board}]
    base_mask = np.uint64(hand_mask([*hole, *board]))
    now = int(score_masks(np.array([base_mask]))[0]) >> 20

    def improves(extra: np.ndarray, extra_cards: np.ndarray) -> np.ndarray:
        full = score_masks(base_mask | extra) >> 20
        return (full > now) & (full > _board_category(board, extra_cards))

    d = np.array(deck)
    one = improves(CARD_MASKS[d], d[:, None])
    cats = score_masks(base_mask | CARD_MASKS[d]) >> 20
    outs = d[one]
    by_cat: dict[str, list[int]] = {}
    for c, k in zip(outs.tolist(), cats[one].tolist(), strict=True):
        by_cat.setdefault(CATEGORIES[k], []).append(c)
    p1 = len(outs) / len(deck)
    if len(board) == 4:
        river = p1
    else:
        i, j = np.triu_indices(len(d), 1)
        pair = np.stack([d[i], d[j]], axis=1)
        river = float(improves(CARD_MASKS[d[i]] | CARD_MASKS[d[j]], pair).mean())
    return Draws(tuple(outs.tolist()), {k: tuple(v) for k, v in by_cat.items()}, p1, river)


def _board_category(board: Sequence[int], extra: np.ndarray) -> np.ndarray:
    """Categoría que forman solo las cartas comunitarias (4 o 5 cartas)."""
    m = np.uint64(hand_mask(board)) | np.bitwise_or.reduce(CARD_MASKS[extra], axis=1)
    return score_masks(m) >> 20


def format_amount(value: float | None, unit: str, bb: float, currency: str = "") -> str:
    """unit: 'fichas' (con moneda si la hay), 'unidades' o 'bb'."""
    if value is None:
        return "?"
    if unit == "bb":
        return f"{value / bb:.1f}".rstrip("0").rstrip(".") + " BB"
    s = f"{value:,.2f}"
    if s.endswith(".00"):
        s = s[:-3]
    return (currency + s) if unit == "fichas" else s
