"""Manos aleatorias legales de principio a fin: ninguna excepción ni acción ilegal."""

import math
import random

import pytest

from kbpoker.core.state import EPS, Action, Player, Street, TableState
from kbpoker.stats.equity import EquityEngine, Precision
from kbpoker.stats.metrics import Rake
from kbpoker.strategy import explain
from kbpoker.strategy.engine import AnalysisOptions, analyze

A = Action


def play(rng: random.Random, visit) -> None:
    n = rng.randint(2, 9)
    seats = sorted(rng.sample(range(1, 10), n))
    players = [
        Player(i, f"P{i}", round(rng.choice([1, 5, 12, 40, 100, 300]) * rng.uniform(0.5, 1.5), 2))
        if i in seats else Player(i, empty=True) for i in range(1, 10)
    ]  # fmt: skip
    s = TableState(9, players, rng.choice(seats), 0.5, 1.0)
    deck = rng.sample(range(52), 52)
    s.hero = rng.choice(seats)
    s.player(s.hero).cards = (deck.pop(), deck.pop())
    order = s.dealt_seats()
    if n == 2:
        order = order[::-1]
    s.post_blind(order[0], min(0.5, s.player(order[0]).stack))
    s.post_blind(order[1], min(1.0, s.player(order[1]).stack))
    total = sum(p.stack + p.committed for p in s.players if not p.empty)
    first = 2 % n
    for street in Street:
        if street is not Street.PREFLOP:
            s.next_street([deck.pop() for _ in range(street.board_len - len(s.board))])
            first = 0 if n > 2 else 1
        acted: set[int] = set()
        i, guard = first, 0
        while len(s.active) > 1 and guard < 60:
            guard += 1
            seat = order[i % n]
            i += 1
            p = s.player(seat)
            pending = [
                q for q in s.active
                if not q.all_in and (q.seat not in acted or q.bet < s.current_bet - EPS)
            ]  # fmt: skip
            if not pending or (len([q for q in s.active if not q.all_in]) == 1
                               and s.to_call(pending[0].seat) <= EPS):  # fmt: skip
                break
            if p not in pending:
                continue
            legal = s.legal_actions(seat)
            assert legal
            s.to_act = seat
            if seat == s.hero:
                visit(s)
            weights = {A.FOLD: 2, A.CHECK: 5, A.CALL: 5, A.BET: 2, A.RAISE: 1.5, A.ALL_IN: 0.4}
            la = rng.choices(legal, [weights[a.action] for a in legal])[0]
            to = la.amount
            if la.action in (A.BET, A.RAISE):
                to = min(la.max_amount, la.amount * rng.uniform(1, 3))
            s.apply(seat, la.action, to)
            acted.add(seat)
            have = sum(q.stack + q.committed for q in s.players if not q.empty)
            assert have == pytest.approx(total)
            assert sum(x.amount for x in s.pots()) == pytest.approx(s.pot)
        if len(s.active) < 2:
            return


@pytest.mark.parametrize("seed", range(8))
def test_random_hands(seed):
    rng = random.Random(seed)
    eng = EquityEngine(threads=1)
    opt = AnalysisOptions(
        Precision.FAST, Rake(0.05, 3), rng.choice(["ajustado", "normal", "suelto"])
    )
    count = 0

    def visit(s: TableState) -> None:
        nonlocal count
        count += 1
        a = analyze(s, eng, opt)
        r = a.recommendation
        assert r is not None and s.is_legal(s.hero, r.action, r.to), (r, s.legal_actions(s.hero))
        assert all(math.isfinite(o.ev) for o in r.options)
        assert sum(x.win for x in a.seats.values()) <= 1 + 1e-9
        for x in a.seats.values():
            assert -1e-9 <= x.win <= 1 + 1e-9 and x.win + x.tie <= 1 + 1e-9
        stack = s.player(s.hero).stack
        assert all(o.ev >= -stack - 1e-6 for o in r.options)
        assert explain.brief(a, s.hero) and explain.advanced(a, s.hero)

    for _ in range(25):
        play(rng, visit)
    assert count > 15
