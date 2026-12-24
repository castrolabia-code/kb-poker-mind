"""Estimación explícita de rangos rivales a partir de acciones públicas.

Todo lo que hay aquí son SUPUESTOS declarados, no información: nunca se leen las
cartas de un rival para estimar su rango. Cada rango lleva su descripción para
que la interfaz pueda mostrar de dónde sale.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from kbpoker.core.evaluator import _POP, hand_mask, score_masks
from kbpoker.core.state import Action, Player, Street, TableState
from kbpoker.stats import ranges as rg

from .preflop import STYLE_FACTOR, open_fraction


@dataclass
class VillainRange:
    weights: np.ndarray
    description: str
    assumed: bool = True

    @property
    def fraction(self) -> float:
        return rg.fraction(self.weights)


THREE_BET = 0.06
FOUR_BET = 0.03
FIVE_BET = 0.018


def _behind_at_open(state: TableState, seat: int, acted_before: set[int]) -> int:
    order = state.dealt_seats()
    order = order[2:] + order[:2] if len(order) > 2 else order[::-1]
    i = order.index(seat)
    return sum(1 for s in order[i + 1 :] if s not in acted_before)


def _with_traps(hi: float, lo: float, trap: float = 0.25) -> np.ndarray:
    """Rango de pago: manos medias completas y las mejores con peso reducido."""
    return np.maximum(rg.top_range(hi, lo), trap * rg.top_range(lo)) if lo > 0 else rg.top_range(hi)


def _preflop(state: TableState, p: Player, factor: float) -> tuple[np.ndarray, str]:
    f = lambda x: min(1.0, x * factor)  # noqa: E731
    recs = [r for r in state.history if r.street is Street.PREFLOP and not r.is_blind]
    if not recs:
        return _from_snapshot(state, p, f)
    weights, desc = np.ones(rg.N_COMBOS), "cualquier mano (aún no actuó)"
    acted: set[int] = set()
    open_pct = 0.20
    for r in recs:
        aggressive = r.action in (Action.BET, Action.RAISE)
        if aggressive and r.raises_before == 0:
            open_pct = open_fraction(_behind_at_open(state, r.seat, acted))
        acted.add(r.seat)
        if r.seat != p.seat:
            continue
        n = r.raises_before
        if aggressive:
            pct = f([open_pct, THREE_BET, FOUR_BET, FIVE_BET][min(n, 3)])
            weights = rg.top_range(pct)
            what = ["apertura", "resubida (3-bet)", "4-bet", "5-bet o más"][min(n, 3)]
            desc = f"{what}: mejor {pct:.0%}"
        elif r.action is Action.CALL:
            if n == 0:
                weights, desc = _with_traps(f(0.45), 0.10), f"entra igualando: hasta {f(0.45):.0%}"
            elif n == 1:
                is_bb = state.positions().get(p.seat) == "BB"
                hi = f(min(0.5, open_pct * (1.3 if is_bb else 0.85) + 0.03))
                weights, desc = _with_traps(hi, THREE_BET), f"paga una subida: hasta {hi:.0%}"
            else:
                hi = f(0.12 if n == 2 else 0.05)
                weights = _with_traps(hi, FOUR_BET if n == 2 else FIVE_BET, 0.5)
                desc = f"paga una resubida: hasta {hi:.0%}"
        elif r.action is Action.CHECK:
            weights, desc = _with_traps(1.0, 0.12), "ciega grande que pasa: sin las mejores manos"
    return weights, desc


def _from_snapshot(state: TableState, p: Player, f) -> tuple[np.ndarray, str]:
    """Sin historial (imagen o escenario manual): solo se ve lo apostado."""
    if state.street is Street.PREFLOP:
        top = state.current_bet
        if p.bet >= top - 1e-9 and p.bet > state.big_blind * 1.01:
            pct = f(THREE_BET if p.bet > 6 * state.big_blind else 0.20)
            return rg.top_range(pct), f"ha subido (sin historial): mejor {pct:.0%}"
        return np.ones(rg.N_COMBOS), "cualquier mano (sin historial)"
    pct = f(0.40)
    return rg.top_range(pct), f"sin historial preflop: mejor {pct:.0%} supuesto"


def _has_straight_draw(any_mask: np.ndarray) -> np.ndarray:
    """Al menos 4 de 5 rangos consecutivos."""
    out = np.zeros(any_mask.shape, bool)
    ext = (any_mask << 1) | (any_mask >> 12 & 1)  # as también como carta baja
    for lo in range(10):
        out |= _POP[(ext >> lo) & 0b11111] >= 4
    return out


def strength_percentile(weights: np.ndarray, board: list[int]) -> np.ndarray:
    """0 = peor, 1 = mejor combinación del rango en esta mesa (proyectos bonificados)."""
    if not board:
        return 1.0 - rg.class_percentile()[rg.COMBO_CLASS]
    m = rg.COMBO_MASKS | np.uint64(hand_mask(board))
    s = score_masks(m).astype(np.int64)
    live = weights > 0
    order = np.sort(s[live])
    pct = np.zeros(len(s))
    if len(order):
        lo = np.searchsorted(order, s, side="left")
        hi = np.searchsorted(order, s, side="right")
        pct = (lo + hi) / (2 * len(order))
    if len(board) < 5:
        lanes = [((m >> np.uint64(16 * i)) & np.uint64(0x1FFF)).astype(np.intp) for i in range(4)]
        fd = np.zeros(len(s), bool)
        for i, lane in enumerate(lanes):
            own = ((rg.COMBO_MASKS >> np.uint64(16 * i)) & np.uint64(0x1FFF)) > 0
            fd |= (_POP[lane] == 4) & own
        any_ = lanes[0] | lanes[1] | lanes[2] | lanes[3]
        board_any = 0
        for c in board:
            board_any |= 1 << (c >> 2)
        sd = _has_straight_draw(any_) & ~_has_straight_draw(np.array([board_any]))[0]
        bonus = 0.70 if len(board) == 3 else 0.60
        pct = np.where(fd, np.maximum(pct, bonus), pct)
        pct = np.where(sd, np.maximum(pct, bonus - 0.10), pct)
    return pct


def narrow(weights: np.ndarray, board: list[int], action: Action, size: float | None) -> np.ndarray:
    """Repondera el rango tras una acción postflop. `size` = apuesta / bote."""
    pct = strength_percentile(weights, board)
    size = 0.66 if size is None else size
    if action is Action.RAISE:
        mult = np.where(pct >= 0.80, 1.0, 0.12)
    elif action is Action.BET:
        value = min(0.55, max(0.25, 0.55 - 0.2 * size))
        mult = np.where(pct >= 1 - value, 1.0, 0.30)
    elif action is Action.CALL:
        keep = min(0.85, 1 / (1 + size) + 0.05)
        mult = np.where(pct >= 1 - keep, 1.0, 0.12)
        mult = np.where(pct >= 0.92, 0.55, mult)
    else:  # CHECK
        mult = np.where(pct >= 0.85, 0.6, 1.0)
    return weights * mult


def estimate(state: TableState, seat: int, style: str = "normal") -> VillainRange:
    """Rango supuesto del rival `seat` en este punto de la mano."""
    override = state.range_overrides.get(seat)
    if override:
        return VillainRange(rg.parse_range(override), f"definido por el usuario: {override}")
    p = state.player(seat)
    weights, desc = _preflop(state, p, STYLE_FACTOR.get(style, 1.0))
    notes = []
    post = [r for r in state.history if r.street is not Street.PREFLOP]
    for r in post:
        if r.seat != seat or r.action is Action.FOLD:
            continue
        board = state.board[: r.street.board_len]
        weights = narrow(rg.remove_cards(weights, board), board, r.action, r.fraction)
        notes.append({"CHECK": "pasa", "CALL": "paga", "BET": "apuesta"}.get(r.action, "sube"))
    if not post and state.board and p.bet > 0:
        pot = (state.pot or 0) - p.bet
        weights = narrow(
            rg.remove_cards(weights, state.board), state.board, Action.BET,
            p.bet / pot if pot > 0 else None,
        )  # fmt: skip
        notes.append("apuesta")
    if notes:
        desc += "; después " + ", ".join(notes)
    return VillainRange(weights, desc)


def known(cards: tuple[int, int]) -> VillainRange:
    return VillainRange(rg.single(cards), "cartas mostradas", assumed=False)
