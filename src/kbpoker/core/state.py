"""Estado de una mano de NLHE: reglas, acciones válidas y botes.

El mismo modelo sirve para manos reproducidas acción a acción y para estados
parciales obtenidos de una imagen. En estos últimos algunos importes pueden ser
`None` (desconocidos): nunca se rellenan con valores inventados.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from enum import StrEnum

from .cards import card_str

EPS = 1e-6


class Street(StrEnum):
    PREFLOP = "preflop"
    FLOP = "flop"
    TURN = "turn"
    RIVER = "river"

    @property
    def board_len(self) -> int:
        return {"preflop": 0, "flop": 3, "turn": 4, "river": 5}[self.value]


STREETS = tuple(Street)


def street_for_board(n: int) -> Street:
    for s in STREETS:
        if s.board_len == n:
            return s
    raise StateError(f"Número de cartas comunitarias imposible: {n}")


class Action(StrEnum):
    FOLD = "FOLD"
    CHECK = "CHECK"
    CALL = "CALL"
    BET = "BET"
    RAISE = "RAISE"
    ALL_IN = "ALL-IN"


ACTION_ES = {
    Action.FOLD: "Retirarse",
    Action.CHECK: "Pasar",
    Action.CALL: "Igualar",
    Action.BET: "Apostar",
    Action.RAISE: "Subir",
    Action.ALL_IN: "Todas las fichas",
}


class StateError(ValueError):
    pass


@dataclass
class Player:
    seat: int
    name: str = ""
    stack: float | None = None  # fichas detrás
    bet: float = 0.0  # comprometido en la calle actual
    committed: float = 0.0  # comprometido en toda la mano, incluida `bet`
    cards: tuple[int, int] | None = None
    revealed: bool = False  # cartas públicas (mostradas) en este punto de la mano
    folded: bool = False
    empty: bool = False

    @property
    def in_hand(self) -> bool:
        return not self.folded and not self.empty

    @property
    def all_in(self) -> bool:
        return self.in_hand and self.stack is not None and self.stack <= EPS


@dataclass
class LegalAction:
    action: Action
    amount: float = 0.0  # fichas a añadir (CALL) o total de la calle (BET/RAISE/ALL-IN)
    max_amount: float = 0.0


@dataclass
class Pot:
    amount: float
    eligible: tuple[int, ...]  # asientos con derecho al bote


@dataclass
class ActionRecord:
    street: Street
    seat: int
    action: Action
    to: float  # total apostado por el jugador en la calle tras actuar
    is_blind: bool = False
    raises_before: int = 0
    fraction: float | None = None  # apuesta / bote en el momento de actuar


@dataclass
class TableState:
    n_seats: int
    players: list[Player]
    button: int  # asiento del dealer
    small_blind: float = 0.5
    big_blind: float = 1.0
    board: list[int] = field(default_factory=list)
    hero: int | None = None
    to_act: int | None = None
    # Bote de calles anteriores (sin las apuestas en curso). None = desconocido.
    collected: float | None = 0.0
    min_raise: float = 1.0
    history: list[ActionRecord] = field(default_factory=list)
    label: str = ""
    finished: bool = False
    currency: str = ""
    # Rangos rivales fijados por el usuario: asiento -> texto ('22+, ATs+').
    range_overrides: dict[int, str] = field(default_factory=dict)
    bb_known: bool = True
    positions_known: bool = True

    def __post_init__(self) -> None:
        if not 2 <= self.n_seats <= 9:
            raise StateError("Se admiten mesas de hasta 9 jugadores")

    # --- consultas -------------------------------------------------------
    @property
    def street(self) -> Street:
        return street_for_board(len(self.board))

    def player(self, seat: int) -> Player:
        for p in self.players:
            if p.seat == seat:
                return p
        raise StateError(f"Asiento inexistente: {seat}")

    @property
    def active(self) -> list[Player]:
        return [p for p in self.players if p.in_hand]

    @property
    def pot(self) -> float | None:
        """Bote total, apuestas en curso incluidas."""
        if self.collected is None:
            return None
        return self.collected + sum(p.bet for p in self.players)

    @property
    def current_bet(self) -> float:
        return max((p.bet for p in self.players), default=0.0)

    def to_call(self, seat: int) -> float:
        p = self.player(seat)
        due = max(0.0, self.current_bet - p.bet)
        return due if p.stack is None else min(due, p.stack)

    def effective_stack(self, seat: int) -> float | None:
        """Máximo que `seat` puede perder aún frente al rival activo más profundo."""
        me = self.player(seat)
        others = [p for p in self.active if p.seat != seat]
        if me.stack is None or not others or any(p.stack is None for p in others):
            return None
        return min(me.stack + me.bet, max(p.stack + p.bet for p in others)) - me.bet

    def spr(self, seat: int) -> float | None:
        eff, pot = self.effective_stack(seat), self.pot
        return None if eff is None or not pot else eff / pot

    def dealt_seats(self) -> list[int]:
        """Asientos ocupados en orden de reparto, empezando tras el dealer."""
        seats = sorted(p.seat for p in self.players if not p.empty)
        after = [s for s in seats if s > self.button]
        return after + [s for s in seats if s <= self.button]

    def positions(self) -> dict[int, str]:
        order = self.dealt_seats()
        n = len(order)
        if n == 0:
            return {}
        if n == 2:  # mano a mano: el dealer es la ciega pequeña
            return {order[1]: "BTN", order[0]: "BB"}
        middle = {
            0: [], 1: ["UTG"], 2: ["UTG", "CO"], 3: ["UTG", "HJ", "CO"],
            4: ["UTG", "LJ", "HJ", "CO"], 5: ["UTG", "UTG+1", "LJ", "HJ", "CO"],
            6: ["UTG", "UTG+1", "UTG+2", "LJ", "HJ", "CO"],
        }[n - 3]  # fmt: skip
        names = ["SB", "BB", *middle, "BTN"]
        return dict(zip(order, names, strict=True))

    def postflop_order(self) -> list[int]:
        return [s for s in self.dealt_seats() if self.player(s).in_hand]

    def in_position(self, seat: int) -> bool:
        order = [s for s in self.postflop_order() if not self.player(s).all_in or s == seat]
        return bool(order) and order[-1] == seat

    # --- reglas ----------------------------------------------------------
    def legal_actions(self, seat: int) -> list[LegalAction]:
        p = self.player(seat)
        if not p.in_hand or self.finished or (p.stack is not None and p.stack <= EPS):
            return []
        if p.stack is None:
            raise StateError("Fichas del jugador desconocidas")
        due = max(0.0, self.current_bet - p.bet)
        total = p.bet + p.stack
        rivals = [q for q in self.active if q.seat != seat]
        # Subir exige un rival con fichas que pueda pagar más que la apuesta actual.
        can_bet = self._betting_open(seat) and any(
            q.stack is None or (q.stack > EPS and q.bet + q.stack > self.current_bet + EPS)
            for q in rivals
        )
        out: list[LegalAction] = []
        if due > EPS:
            out.append(LegalAction(Action.FOLD))
            if p.stack <= due + EPS:
                out.append(LegalAction(Action.ALL_IN, total, total))
                return out
            out.append(LegalAction(Action.CALL, due, due))
        else:
            out.append(LegalAction(Action.CHECK))
        if can_bet:
            kind = Action.RAISE if self.current_bet > EPS else Action.BET
            lo = self.current_bet + self.min_raise if kind is Action.RAISE else self.big_blind
            if total > lo + EPS:
                out.append(LegalAction(kind, lo, total))
            out.append(LegalAction(Action.ALL_IN, total, total))
        return out

    def _betting_open(self, seat: int) -> bool:
        """Un all-in inferior a una subida completa no reabre la acción a quien ya actuó."""
        level = self.big_blind if self.street is Street.PREFLOP else 0.0
        step = self.big_blind
        last_full, acted = -1, -2
        for i, r in enumerate(self.history):
            if r.street != self.street or r.is_blind:
                continue
            if r.action in (Action.BET, Action.RAISE):
                if r.to - level >= step - EPS:
                    step, last_full = r.to - level, i
                level = max(level, r.to)
            if r.seat == seat:
                acted = i
        return acted == -2 or acted < last_full

    def is_legal(self, seat: int, action: Action, to: float = 0.0) -> bool:
        for la in self.legal_actions(seat):
            if la.action is action:
                if action in (Action.BET, Action.RAISE):
                    return la.amount - EPS <= to <= la.max_amount + EPS
                return True
        return False

    def pots(self) -> list[Pot]:
        """Bote principal y secundarios a partir de lo comprometido por cada jugador."""
        live = sorted({round(p.committed, 6) for p in self.active if p.committed > EPS})
        pots: list[Pot] = []
        prev = 0.0
        for level in live:
            amount = sum(max(0.0, min(p.committed, level) - prev) for p in self.players)
            # Quien no está all-in y aún no ha igualado conserva su opción al bote.
            eligible = tuple(
                p.seat for p in self.active if p.committed >= level - EPS or not p.all_in
            )
            if pots and pots[-1].eligible == eligible:
                pots[-1].amount += amount
            else:
                pots.append(Pot(amount, eligible))
            prev = level
        # Fichas de retirados por encima del último nivel activo: van al último bote.
        extra = sum(max(0.0, p.committed - prev) for p in self.players)
        if pots and extra > EPS:
            pots[-1].amount += extra
        known = sum(p.amount for p in pots)
        total = self.pot
        if total is not None and total - known > 1e-4:
            # Imagen sin historial: la diferencia pertenece al bote principal.
            seats = tuple(p.seat for p in self.active)
            if pots and pots[0].eligible == seats:
                pots[0].amount += total - known
            else:
                pots.insert(0, Pot(total - known, seats))
        return pots

    # --- reproducción ----------------------------------------------------
    def clone(self) -> TableState:
        return copy.deepcopy(self)

    def _put(self, p: Player, to: float) -> None:
        add = max(0.0, to - p.bet)
        if p.stack is not None:
            if add > p.stack + 0.011:  # tolerancia de redondeo de céntimos
                raise StateError(f"{p.name or p.seat} no tiene fichas suficientes")
            add = min(add, p.stack)
            p.stack -= add
        p.bet += add
        p.committed += add

    def post_blind(self, seat: int, amount: float, live: bool = True) -> None:
        p = self.player(seat)
        if live:
            self._put(p, p.bet + amount)
        else:  # ante o ciega muerta: va directamente al bote
            p.stack = None if p.stack is None else max(0.0, p.stack - amount)
            p.committed += amount
            self.collected = (self.collected or 0.0) + amount
        self.history.append(ActionRecord(self.street, seat, Action.BET, p.bet, is_blind=True))
        self.min_raise = self.big_blind

    def apply(self, seat: int, action: Action, to: float = 0.0) -> None:
        p = self.player(seat)
        if not p.in_hand:
            raise StateError(f"El asiento {seat} no está en la mano")
        cur = self.current_bet
        pot = self.pot or 0.0
        raises = sum(
            1
            for r in self.history
            if r.street == self.street and not r.is_blind and r.action in (Action.BET, Action.RAISE)
        )
        rec = ActionRecord(self.street, seat, action, cur, raises_before=raises)
        if action is Action.FOLD:
            p.folded = True
        elif action is Action.CHECK:
            if cur - p.bet > EPS:
                raise StateError("No se puede pasar ante una apuesta")
        elif action is Action.CALL:
            self._put(p, cur if p.stack is None else min(cur, p.bet + p.stack))
        else:
            if to <= cur + EPS:  # all-in por menos que la apuesta: es un call
                self._put(p, to)
                rec.action = Action.CALL
            else:
                due = cur - p.bet
                rec.fraction = (to - cur) / (pot + due) if pot + due > 0 else None
                self._put(p, to)
                rec.action = Action.RAISE if cur > EPS else Action.BET
                if to - cur >= self.min_raise - EPS:
                    self.min_raise = to - cur
        rec.to = p.bet
        self.history.append(rec)

    def next_street(self, cards: list[int]) -> None:
        self.collected = (self.collected or 0.0) + sum(p.bet for p in self.players)
        for p in self.players:
            p.bet = 0.0
        self.board = [*self.board, *cards]
        self.min_raise = self.big_blind

    # --- coherencia ------------------------------------------------------
    def problems(self) -> list[str]:
        """Incoherencias que impiden calcular. Lista vacía = estado utilizable."""
        out: list[str] = []
        if len(self.board) not in (0, 3, 4, 5):
            out.append(f"Hay {len(self.board)} cartas comunitarias; deben ser 0, 3, 4 o 5.")
        seen: dict[int, str] = {}
        groups = [("mesa", self.board)] + [
            (p.name or f"asiento {p.seat}", p.cards) for p in self.players if p.cards
        ]
        for who, cards in groups:
            for c in cards:
                if c in seen:
                    out.append(f"Carta duplicada {card_str(c)}: {seen[c]} y {who}.")
                seen[c] = who
        if self.hero is None:
            out.append("No se ha identificado el asiento del usuario.")
        else:
            h = self.player(self.hero)
            if h.empty:
                out.append("El asiento del usuario está vacío.")
            elif not h.folded and h.cards is None:
                out.append("Faltan las cartas del usuario.")
        if len(self.active) < 2:
            out.append("Se necesitan al menos dos jugadores activos.")
        for p in self.players:
            if (p.stack is not None and p.stack < -EPS) or p.bet < -EPS:
                out.append(f"Importe negativo en el asiento {p.seat}.")
        return out
