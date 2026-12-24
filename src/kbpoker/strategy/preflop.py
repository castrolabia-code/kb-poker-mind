"""Clasificación preflop: nivel básico (la mano) y contextual (la situación)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from kbpoker.core.cards import RANKS
from kbpoker.core.state import Action, Street, TableState
from kbpoker.stats.ranges import class_index, class_percentile, hand_class, preflop_tables

# HEURÍSTICA: fracción de manos con la que se abre subiendo según cuántos rivales
# quedan por actuar. Vale para 6–9 jugadores: lo que importa es quién queda detrás.
OPEN_BY_BEHIND = {8: 0.11, 7: 0.125, 6: 0.15, 5: 0.175, 4: 0.21, 3: 0.27, 2: 0.42, 1: 0.42}
HEADS_UP_OPEN = 0.75  # HEURÍSTICA: mano a mano el botón actúa último tras el flop

PREMIUM = {"AA", "KK", "QQ", "JJ", "AKs", "AKo"}

STYLE_FACTOR = {"ajustado": 0.75, "normal": 1.0, "suelto": 1.35}


def open_fraction(behind: int) -> float:
    return OPEN_BY_BEHIND[min(max(behind, 1), 8)]


def basic_category(cards: tuple[int, int]) -> str:
    """Premium / fuerte / intermedia / especulativa / débil, sin contexto."""
    name = hand_class(cards)
    pct = class_percentile()[class_index(name)]
    hi, lo = RANKS.index(name[0]), RANKS.index(name[1])
    suited = name.endswith("s")
    if name in PREMIUM:
        return "Mano premium"
    if pct <= 0.085:
        return "Mano fuerte"
    small_pair = hi == lo and hi <= RANKS.index("6")
    low_suited_ace = suited and hi == 12 and lo <= RANKS.index("8")
    if pct <= 0.20 and not small_pair and not low_suited_ace:
        return "Mano intermedia"
    if hi == lo or (suited and (hi == 12 or (hi - lo <= 2 and lo >= 2) or lo >= 6)):
        return "Mano especulativa"
    if pct <= 0.35:
        return "Mano intermedia"
    return "Mano débil"


@dataclass
class PreflopContext:
    position: str
    players: int
    behind: int  # activos que aún deben actuar tras el usuario
    raises: int
    limpers: int
    opener: int | None
    effective_bb: float | None


def context(state: TableState, seat: int) -> PreflopContext:
    raises = limpers = 0
    opener = None
    acted: set[int] = set()
    for r in state.history:
        if r.street is not Street.PREFLOP or r.is_blind:
            continue
        acted.add(r.seat)
        if r.action in (Action.BET, Action.RAISE):
            raises += 1
            opener = opener or r.seat
            acted = {r.seat}
        elif r.action is Action.CALL and raises == 0:
            limpers += 1
    if not any(not r.is_blind for r in state.history) and state.street is Street.PREFLOP:
        # Estado leído de una imagen: se deduce de las apuestas visibles.
        top = max(state.players, key=lambda p: p.bet)
        if top.bet > state.big_blind * 1.01:
            raises, opener = 1, top.seat
    behind = [p.seat for p in state.active if p.seat != seat and p.seat not in acted]
    if raises == 0 and state.street is Street.PREFLOP:
        order = state.dealt_seats()
        order = order[2:] + order[:2] if len(order) > 2 else order[::-1]
        after = order[order.index(seat) + 1 :] if seat in order else []
        behind = [s for s in after if state.player(s).in_hand]
    eff = state.effective_stack(seat)
    if eff is not None:
        eff = (eff + state.player(seat).bet) / state.big_blind
    return PreflopContext(
        position=state.positions().get(seat, "?"),
        players=len(state.dealt_seats()),
        behind=len(behind),
        raises=raises,
        limpers=limpers,
        opener=opener,
        effective_bb=eff,
    )


@dataclass
class PushFold:
    frequency: float
    stack_bb: float
    exploitability: float
    role: str  # 'push' o 'call'


def push_fold(state: TableState, seat: int) -> PushFold | None:
    """Solución verificada ciega contra ciega; None si la situación no es esa."""
    hero = state.player(seat)
    if state.street is not Street.PREFLOP or hero.cards is None or len(state.active) != 2:
        return None
    if abs(state.small_blind * 2 - state.big_blind) > 1e-6 * state.big_blind:
        return None
    if state.collected:  # hay antes u otras fichas muertas: el juego resuelto es otro
        return None
    order = state.dealt_seats()
    if len(order) < 2:
        return None
    sb, bb = (order[0], order[1]) if len(order) > 2 else (order[1], order[0])
    if {p.seat for p in state.active} != {sb, bb}:
        return None
    if any(p.bet > 0 for p in state.players if p.seat not in (sb, bb)):
        return None
    ctx = context(state, seat)
    eff = ctx.effective_bb
    t = preflop_tables()
    if eff is None or not t["pf_stacks"][0] <= eff <= t["pf_stacks"][-1]:
        return None
    i = int(np.abs(t["pf_stacks"] - eff).argmin())
    cls = class_index(hand_class(hero.cards))
    rival = state.player(bb if seat == sb else sb)
    if seat == sb and ctx.raises == 0 and abs(hero.bet - state.small_blind) < 1e-6:
        table, role = "pf_push", "push"
    elif seat == bb and ctx.raises == 1 and (rival.all_in or rival.bet >= hero.bet + hero.stack):
        table, role = "pf_call", "call"
    else:
        return None
    return PushFold(
        float(t[table][i, cls]), float(t["pf_stacks"][i]), float(t["pf_exploit"][i]), role
    )
