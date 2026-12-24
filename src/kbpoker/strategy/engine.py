"""Motor estratégico híbrido: porcentajes por jugador y EV estimado de cada acción.

Modelo de EV (una decisión vista, sin resolver el árbol completo):

* FOLD = 0 (referencia).
* CHECK / CALL: equity × realización × bote − coste.
* BET / RAISE: los rivales, en conjunto, se retiran con la frecuencia que hace
  indiferente un farol puro (α = riesgo / (riesgo + bote)); continúa la parte
  fuerte de cada rango y la equity se recalcula contra esa parte.

No es un solver. Cada recomendación declara su tipo (`Basis`) y sus supuestos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np

from kbpoker.core.cards import CardError
from kbpoker.core.evaluator import category, score
from kbpoker.core.state import EPS, Action, Street, TableState
from kbpoker.stats import metrics as mt
from kbpoker.stats import ranges as rg
from kbpoker.stats.equity import (
    CancelToken,
    EquityEngine,
    EquityRequest,
    EquityResult,
    Precision,
    equity_vs_combos,
)

from . import preflop as pf
from .villains import VillainRange, estimate, known, strength_percentile

MULTIWAY_DEFENSE = 0.30  # HEURÍSTICA: defensa mínima de cada rival en botes multijugador
MIN_BLUFF_EQUITY = 0.20  # HEURÍSTICA: equity mínima para farolear ante una apuesta o a varios


class Basis(StrEnum):
    VERIFIED = "Solución verificada"
    APPROX = "Aproximación"
    HEURISTIC = "Regla heurística"


class AnalysisBlocked(Exception):
    """Faltan datos críticos o son incoherentes: hay que corregirlos a mano."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__(" ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class AnalysisOptions:
    precision: Precision = Precision.AUTO
    rake: mt.Rake = mt.Rake()
    style: str = "normal"
    use_revealed: bool = False  # usar cartas rivales mostradas antes del final
    seed: int | None = None


@dataclass
class SeatResult:
    seat: int
    win: float
    tie: float
    equity: float
    margin: float
    known: bool
    range_text: str


@dataclass
class ActionEV:
    action: Action
    to: float  # total en la calle (BET/RAISE/ALL-IN) o fichas a pagar (CALL)
    ev: float
    note: str = ""


@dataclass
class Recommendation:
    action: Action
    to: float
    basis: Basis
    confidence: str  # alta / media / baja
    reason: str  # clave para las plantillas de explicación
    options: list[ActionEV] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    frequency: float | None = None


@dataclass
class Analysis:
    seats: dict[int, SeatResult]
    equity: EquityResult
    recommendation: Recommendation | None
    pot: float | None
    to_call: float
    pot_odds: float
    break_even: float
    spr: float | None
    effective: float | None
    position: str
    hand_name: str
    preflop_category: str | None
    draws: mt.Draws | None
    big_blind: float
    currency: str = ""
    warnings: list[str] = field(default_factory=list)


def _showdown_pots(state: TableState, hero: int) -> list[tuple[float, tuple[int, ...]]]:
    """Botes tras igualar el usuario, solo si hay algún all-in que los divida."""
    after = state.clone()
    if state.to_act == hero and state.to_call(hero) > EPS:
        after.apply(hero, Action.CALL)
    if not any(p.all_in for p in after.active):
        return []
    index = {p.seat: i for i, p in enumerate(after.active)}
    return [
        (p.amount, tuple(index[s] for s in p.eligible))
        for p in after.pots()
        if len(p.eligible) > 1 and (hero not in index or hero in p.eligible)
    ]


def analyze(
    state: TableState,
    engine: EquityEngine,
    options: AnalysisOptions = AnalysisOptions(),
    token: CancelToken | None = None,
) -> Analysis:
    token = token or CancelToken()
    problems = state.problems()
    if problems:
        raise AnalysisBlocked(problems)
    assert state.hero is not None
    hero = state.player(state.hero)
    active = state.active
    ranges: dict[int, VillainRange] = {}
    for p in active:
        if p.seat == hero.seat:
            assert p.cards is not None
            ranges[p.seat] = known(p.cards)
        elif p.cards and p.revealed and (state.finished or options.use_revealed):
            ranges[p.seat] = known(p.cards)
        else:
            try:
                ranges[p.seat] = estimate(state, p.seat, options.style)
            except rg.RangeError as exc:
                raise AnalysisBlocked([f"Rango del asiento {p.seat}: {exc}"]) from None
    dead = list(hero.cards) if hero.folded and hero.cards else []
    pots = _showdown_pots(state, hero.seat) if state.pot is not None else []
    req = EquityRequest(
        [ranges[p.seat].weights for p in active], state.board, dead, pots, options.seed
    )
    try:
        eq = engine.compute(req, options.precision, token)
    except CardError as exc:
        raise AnalysisBlocked([str(exc)]) from None

    seats = {
        p.seat: SeatResult(
            p.seat, r.win, r.tie, r.equity, mt_margin(r.win_se), not ranges[p.seat].assumed,
            ranges[p.seat].description,
        )
        for p, r in zip(active, eq.players, strict=True)
    }  # fmt: skip
    flop_seen = bool(state.board)
    to_call = state.to_call(hero.seat) if hero.in_hand else 0.0
    pot = state.pot
    cards = hero.cards
    # Parte del bote que el usuario puede ganar: excluye botes secundarios ajenos y
    # el exceso de una apuesta que no puede cubrir.
    winnable = pot
    if pots and hero.in_hand and to_call > 0:
        winnable = max(0.0, sum(a for a, _ in pots) - to_call)
    out = Analysis(
        seats=seats,
        equity=eq,
        recommendation=None,
        pot=pot,
        to_call=to_call,
        pot_odds=mt.pot_odds(to_call, winnable) if winnable is not None else 0.0,
        break_even=mt.break_even_equity(to_call, winnable, options.rake, flop_seen)
        if winnable is not None
        else 0.0,
        spr=state.spr(hero.seat) if hero.in_hand else None,
        effective=state.effective_stack(hero.seat) if hero.in_hand else None,
        position=state.positions().get(hero.seat, "?"),
        hand_name=category(score([*cards, *state.board])) if cards and state.board else "",
        preflop_category=pf.basic_category(cards) if cards else None,
        draws=mt.draws(cards, state.board) if cards and hero.in_hand else None,
        big_blind=state.big_blind,
        currency=state.currency,
    )
    if state.to_act == hero.seat and hero.in_hand and not state.finished:
        missing = _missing_amounts(state)
        if missing:
            out.warnings.append("Sin recomendación: " + missing)
        elif not hero.all_in:
            out.recommendation = _Decision(state, out, ranges, options, token).recommend()
    return out


def mt_margin(se: float) -> float:
    return 1.959964 * se


def _missing_amounts(state: TableState) -> str:
    if state.pot is None:
        return "el tamaño del bote es desconocido."
    unknown = [str(p.seat) for p in state.active if p.stack is None]
    if unknown:
        return f"fichas desconocidas en los asientos {', '.join(unknown)}."
    if state.pot <= EPS:
        return "el bote está vacío."
    if not state.bb_known:
        return "la ciega grande es desconocida."
    if not state.positions_known:
        return "no se ha confirmado quién es el dealer."
    return ""


class _Decision:
    def __init__(
        self,
        state: TableState,
        an: Analysis,
        ranges: dict[int, VillainRange],
        opt: AnalysisOptions,
        token: CancelToken,
    ) -> None:
        assert state.hero is not None and state.pot is not None
        self.s, self.an, self.ranges, self.opt, self.token = state, an, ranges, opt, token
        self.hero = state.player(state.hero)
        assert self.hero.cards is not None and self.hero.stack is not None
        self.cards = self.hero.cards
        self.stack = self.hero.stack
        self.pot = state.pot
        self.call = state.to_call(self.hero.seat)
        self.villains = [p for p in state.active if p.seat != self.hero.seat]
        self.legal = {a.action: a for a in state.legal_actions(self.hero.seat)}
        self.eq = an.seats[self.hero.seat].equity
        self.ip = state.in_position(self.hero.seat)
        self.river = state.street is Street.RIVER
        self._combo_eq: tuple[np.ndarray, np.ndarray] | None = None

    # --- supuestos -----------------------------------------------------
    def realization(self, all_in: bool = False) -> float:
        """Parte de la equity que se espera cobrar (heurística)."""
        if self.river or all_in or all(v.all_in for v in self.villains):
            return 1.0
        r = 0.97 if self.ip else 0.87
        if self.s.street is Street.PREFLOP:
            name = rg.hand_class(self.cards)
            r += 0.05 if name.endswith("s") else (-0.05 if name.endswith("o") else 0.0)
        r -= 0.02 * max(0, len(self.villains) - 1)
        return r

    def assumptions(self) -> list[str]:
        out = [
            f"Asiento {p.seat}: {self.ranges[p.seat].description}"
            for p in self.villains
            if self.ranges[p.seat].assumed
        ]
        if self.realization(self.call >= self.stack - EPS) < 1:
            out.append(f"Se cobra el {self.realization():.0%} de la equity (posición)")
        rk = self.opt.rake
        out.append(f"Rake {rk.percent:.1%}" if rk.percent else "Sin rake")
        return out

    # --- EV ------------------------------------------------------------
    def _take(self, pot: float) -> float:
        return pot - self.opt.rake.take(pot, True)

    def ev_check(self) -> float:
        return self.eq * self.realization() * self._take(self.pot)

    def ev_call(self) -> float:
        pots = _showdown_pots(self.s, self.hero.seat)
        final = sum(a for a, _ in pots) if pots else self.pot + self.call
        all_in = self.call >= self.stack - EPS
        return self.eq * self.realization(all_in) * self._take(final) - self.call

    def _equity_when_called(self, defend: float) -> tuple[float, float]:
        """(equity media contra la parte que continúa, prob. de que todos se retiren)."""
        if self._combo_eq is None:
            self._combo_eq = equity_vs_combos(
                self.cards, np.ones(rg.N_COMBOS), self.s.board, self.token, max_boards=800
            )
        idx, eq = self._combo_eq
        full = np.zeros(rg.N_COMBOS)
        full[idx] = eq
        valid = np.zeros(rg.N_COMBOS, bool)
        valid[idx] = True
        eqs, conts = [], []
        for v in self.villains:
            w = np.where(valid, self.ranges[v.seat].weights, 0.0)
            if v.all_in:  # ya no puede retirarse
                eqs.append(float(np.average(full, weights=w)))
                conts.append(1.0)
                continue
            order = np.argsort(-strength_percentile(w, self.s.board), kind="stable")
            cum = np.cumsum(w[order])
            limit = defend * cum[-1]
            keep = np.zeros(rg.N_COMBOS)
            keep[order] = np.clip(limit - (cum - w[order]), 0, w[order])
            if keep.sum() <= 0:
                keep = w
            eqs.append(float(np.average(full, weights=keep)))
            conts.append(defend)
        fold_all = float(np.prod([1 - c for c in conts]))
        callers = sum(conts) / max(1 - fold_all, 1e-9)
        base = float(np.average(eqs, weights=conts))
        return base ** max(1.0, callers), fold_all

    def ev_raise(self, to: float) -> float:
        add = to - self.hero.bet
        live = [v for v in self.villains if not v.all_in]
        # Lo que ningún rival puede cubrir se devuelve: no es riesgo ni intimida.
        cover = max((v.bet + (v.stack or 0.0) for v in self.villains), default=0.0)
        risk = min(add, max(0.0, cover - self.hero.bet))
        alpha = risk / (risk + self.pot)
        defend = 1 - alpha ** (1 / max(1, len(live)))
        if len(live) > 1:
            # Con varios rivales cada uno defiende al menos sus manos buenas: suponer que
            # se reparten la defensa mínima haría rentable cualquier farol.
            defend = max(defend, MULTIWAY_DEFENSE)
        eq_c, fold_all = self._equity_when_called(defend)
        # Fichas del rival que paga, limitadas por su stack.
        due = float(
            np.mean([min(max(0.0, to - v.bet), v.stack or 0.0) for v in live]) if live else 0
        )
        all_in = to >= self.hero.bet + self.stack - EPS
        r = 1.0 if all_in or self.river else (1.0 if self.ip else 0.92)
        won = eq_c * r * self._take(self.pot + risk + due) - risk
        return fold_all * self.pot + (1 - fold_all) * won

    def _may_reraise(self) -> bool:
        """HEURÍSTICA: preflop solo se resube con la parte alta; después, no se farolea
        sin equity ante una apuesta ni contra varios rivales.

        El modelo de retirada premiaría cualquier farol; sin un árbol completo que
        modele las resubidas rivales, esa conclusión no sería fiable.
        """
        if self.s.street is not Street.PREFLOP:
            return self.eq >= MIN_BLUFF_EQUITY or (self.call <= EPS and len(self.villains) == 1)
        raises = pf.context(self.s, self.hero.seat).raises
        if raises == 0:
            return True
        pct = rg.class_percentile()[rg.class_index(rg.hand_class(self.cards))]
        return bool(pct <= {1: 0.09, 2: 0.035}.get(raises, 0.025))

    def sizes(self) -> list[tuple[Action, float]]:
        if not self._may_reraise():
            return []
        la = self.legal.get(Action.BET) or self.legal.get(Action.RAISE)
        out: list[tuple[Action, float]] = []
        jam = self.legal.get(Action.ALL_IN)
        total = self.hero.bet + self.stack
        cover = max((v.bet + (v.stack or 0.0) for v in self.villains), default=0.0)
        if la:
            cur, bb = self.s.current_bet, self.s.big_blind
            if self.s.street is Street.PREFLOP:
                targets = [cur * (3.0 if self.ip else 3.8)] if cur > bb + EPS else [2.5 * bb]
            elif la.action is Action.BET:
                targets = [self.pot * f for f in (0.33, 0.66, 1.0)]
            else:
                targets = [cur + (self.pot + self.call) * f for f in (0.6, 1.0)]
            for t in targets:
                t = min(max(t, la.amount), la.max_amount)
                if t < 0.45 * min(total, cover):  # si compromete el stack, mejor all-in
                    out.append((la.action, t))
        if jam and jam.amount > self.s.current_bet + EPS:
            eff = min(self.stack, max(0.0, cover - self.hero.bet))
            if eff <= 2.5 * self.pot or not out:
                out.append((Action.ALL_IN, total))
        return out

    # --- decisión --------------------------------------------------------
    def recommend(self) -> Recommendation | None:
        if not self.legal:
            return None
        rec = None
        if self.s.street is Street.PREFLOP:
            rec = self._verified() or self._open()
        rec = rec or self._by_ev()
        assert rec.action in self.legal, f"acción ilegal: {rec.action}"
        return rec

    def _verified(self) -> Recommendation | None:
        sol = pf.push_fold(self.s, self.hero.seat)
        if sol is None:
            return None
        go = sol.frequency >= 0.5
        total = self.hero.bet + self.stack
        if sol.role == "push":
            action, to = (Action.ALL_IN, total) if go else (Action.FOLD, 0.0)
        elif go:
            action = Action.CALL if Action.CALL in self.legal else Action.ALL_IN
            to = self.call if action is Action.CALL else total
        else:
            action, to = Action.FOLD, 0.0
        return Recommendation(
            action, to, Basis.VERIFIED, "alta" if abs(sol.frequency - 0.5) > 0.4 else "media",
            f"pushfold_{sol.role}", frequency=sol.frequency,
            assumptions=[
                f"Juego reducido a all-in o retirarse con {sol.stack_bb:g} BB efectivas",
                "Equilibrio calculado sin rake ni ante",
                f"Explotabilidad medida: {sol.exploitability:.0e} BB por mano",
            ],
        )  # fmt: skip

    def _open(self) -> Recommendation | None:
        """Bote sin subir: tabla de aperturas por número de rivales por actuar."""
        ctx = pf.context(self.s, self.hero.seat)
        if ctx.raises:
            return None
        cls = rg.class_index(rg.hand_class(self.cards))
        pct = float(rg.class_percentile()[cls])
        heads_up = len(self.s.dealt_seats()) == 2
        limit = pf.HEADS_UP_OPEN if heads_up else pf.open_fraction(ctx.behind)
        if ctx.limpers:
            limit *= 0.75
        if self.call <= EPS:
            limit = 0.12  # ciega grande con opción: subir solo por valor
        play = pct <= limit
        bb = self.s.big_blind
        # HEURÍSTICA: con parte de la ciega ya puesta (o un stack ínfimo) completar es
        # tan barato que muchas manos que no abren sí ven el flop.
        cheap = self.hero.bet > EPS or self.call >= self.stack - EPS
        if not play and self.call > EPS and cheap and self.ev_call() > 0.1 * self.pot:
            can_call = Action.CALL in self.legal
            return Recommendation(
                Action.CALL if can_call else Action.ALL_IN,
                self.call if can_call else self.hero.bet + self.stack,
                Basis.HEURISTIC, "baja", "open_call",
                assumptions=[
                    f"Fuera del rango de subida (mejor {limit:.0%}), pero el precio compensa",
                    *self.assumptions(),
                ],
            )  # fmt: skip
        if play:
            la = self.legal.get(Action.RAISE) or self.legal.get(Action.BET)
            to = (2.5 + ctx.limpers + (0.5 if not self.ip else 0.0)) * bb
            total = self.hero.bet + self.stack
            if la is None or (ctx.effective_bb or 99) <= 10 or to >= 0.4 * total:
                if Action.ALL_IN not in self.legal:
                    return None
                action, to = Action.ALL_IN, total
            else:
                action, to = la.action, min(max(to, la.amount), la.max_amount)
        else:
            action, to = (Action.CHECK if self.call <= EPS else Action.FOLD), 0.0
        gap = abs(pct - limit)
        return Recommendation(
            action, to, Basis.HEURISTIC, "alta" if gap > 0.12 else "media" if gap > 0.03 else "baja",
            "open_yes" if play else ("open_check" if self.call <= EPS else "open_no"),
            assumptions=[
                f"Apertura desde {ctx.position} con {ctx.behind} rivales por actuar: "
                f"mejor {limit:.0%} de manos",
                f"La mano está en el {pct:.0%} superior",
                "Porcentajes de apertura orientativos, no resueltos",
            ],
        )  # fmt: skip

    def _by_ev(self) -> Recommendation:
        opts: list[ActionEV] = []
        if Action.CHECK in self.legal:
            opts.append(ActionEV(Action.CHECK, 0.0, self.ev_check()))
        else:
            opts.append(ActionEV(Action.FOLD, 0.0, 0.0))
            if Action.CALL in self.legal:
                opts.append(ActionEV(Action.CALL, self.call, self.ev_call()))
            elif self.call >= self.stack - EPS:  # igualar exige todas las fichas
                opts.append(ActionEV(Action.ALL_IN, self.hero.bet + self.stack, self.ev_call()))
        passive = max(opts, key=lambda o: o.ev)
        for action, to in self.sizes():
            self.token.check()
            opts.append(ActionEV(action, to, self.ev_raise(to)))
        best = max(opts, key=lambda o: o.ev)
        # El modelo ignora resubidas: subir exige una ventaja mínima sobre lo pasivo.
        aggressive = best not in opts[: 1 + (passive.action is not Action.CHECK)]
        margin = 0.04 * self.pot
        if aggressive and best.ev - passive.ev < margin:
            best = passive
        rest = [o.ev for o in opts if o.action is not best.action]
        gap = (best.ev - max(rest)) / self.pot if rest else 1.0
        noise = self.an.equity.players[0].margin95 if self.an.equity.players else 0.0
        conf = "alta" if gap > 0.25 + noise else "media" if gap > 0.06 + noise else "baja"
        if len(self.villains) > 1 and conf == "alta":
            conf = "media"
        if not any(not r.is_blind for r in self.s.history):
            conf = "baja" if conf != "alta" else "media"
        reason = {
            Action.FOLD: "fold", Action.CHECK: "check", Action.CALL: "call",
        }.get(best.action, "")  # fmt: skip
        if not reason:
            calls_all_in = self.call >= self.stack - EPS and best.action is Action.ALL_IN
            reason = "call" if calls_all_in else "value" if self.eq >= 0.5 else "semibluff"
            if reason == "semibluff" and (self.river or self.eq < 0.2):
                reason = "bluff"
        return Recommendation(
            best.action, best.to, Basis.APPROX, conf, reason, opts, self.assumptions()
        )
