import re

import numpy as np
import pytest

from kbpoker.core.cards import parse_cards
from kbpoker.core.history import parse_text
from kbpoker.core.state import Action, Player, TableState
from kbpoker.stats import ranges as rg
from kbpoker.stats.equity import EquityEngine, Precision
from kbpoker.stats.metrics import Rake
from kbpoker.strategy import explain, preflop, villains
from kbpoker.strategy.engine import AnalysisBlocked, AnalysisOptions, Basis, analyze
from tests.hands import CASH_6MAX, THREE_WAY_ALLIN

A = Action
OPT = AnalysisOptions(Precision.FAST, seed=1)


@pytest.fixture(scope="module")
def eng():
    return EquityEngine()


def game(n=6, stack=100.0, hero=1, cards="Ah Kd", button=1):
    s = TableState(n, [Player(i, f"P{i}", stack) for i in range(1, n + 1)], button)
    s.small_blind, s.big_blind, s.min_raise = 0.5, 1.0, 1.0
    o = s.dealt_seats()
    sb, bb = (o[0], o[1]) if n > 2 else (o[1], o[0])
    s.post_blind(sb, 0.5)
    s.post_blind(bb, 1.0)
    s.hero = s.to_act = hero
    s.player(hero).cards = tuple(parse_cards(cards))
    return s


@pytest.mark.parametrize(
    "cards,cat",
    [
        ("Ah Ad", "Mano premium"), ("Ks Kd", "Mano premium"), ("As Ks", "Mano premium"),
        ("Ah Qd", "Mano fuerte"), ("9h 9d", "Mano fuerte"), ("Kh Qd", "Mano intermedia"),
        ("7h 6h", "Mano especulativa"), ("2h 2d", "Mano especulativa"),
        ("As 4s", "Mano especulativa"), ("7h 2d", "Mano débil"), ("Jh 3d", "Mano débil"),
    ],
)  # fmt: skip
def test_basic_classification(cards, cat):
    assert preflop.basic_category(tuple(parse_cards(cards))) == cat


def test_contextual_classification_depends_on_position(eng):
    """La misma mano se abre en el botón y se tira en primera posición."""
    btn = game(9, hero=1, cards="Kh 9h", button=1)
    for s in range(4, 10):
        btn.apply(s, A.FOLD)
    utg = game(9, hero=4, cards="Kh 9h", button=1)
    assert analyze(btn, eng, OPT).recommendation.action is A.RAISE
    assert analyze(utg, eng, OPT).recommendation.action is A.FOLD


@pytest.mark.parametrize("n", [6, 7, 8, 9])
def test_all_table_sizes(eng, n):
    s = game(n, hero=4 if n > 3 else 1, cards="Ah Ad")
    a = analyze(s, eng, OPT)
    assert len(a.seats) == n and sum(x.equity for x in a.seats.values()) == pytest.approx(1)
    assert a.recommendation.action is A.RAISE and a.recommendation.basis is Basis.HEURISTIC


def test_premium_vs_raise_and_trash_folds(eng):
    for cards, bad in [("Ah Ad", {A.FOLD}), ("7h 2d", {A.CALL, A.RAISE, A.ALL_IN})]:
        s = game(6, hero=1, cards=cards)
        s.apply(4, A.RAISE, 2.5)
        s.apply(5, A.FOLD)
        s.apply(6, A.FOLD)
        assert analyze(s, eng, OPT).recommendation.action not in bad


def test_push_fold_verified(eng):
    s = game(6, stack=8, hero=2, cards="Ah 5d")
    for x in (4, 5, 6, 1):
        s.apply(x, A.FOLD)
    r = analyze(s, eng, OPT).recommendation
    assert r.basis is Basis.VERIFIED and r.action is A.ALL_IN and r.frequency > 0.99
    s.player(2).cards = tuple(parse_cards("7h 2d"))
    assert analyze(s, eng, OPT).recommendation.action is A.FOLD
    deep = game(6, stack=100, hero=2, cards="Ah 5d")
    for x in (4, 5, 6, 1):
        deep.apply(x, A.FOLD)
    assert analyze(deep, eng, OPT).recommendation.basis is not Basis.VERIFIED


def test_push_fold_not_used_with_dead_money(eng):
    s = game(6, stack=8, hero=2, cards="Ah 5d")
    s.apply(4, A.CALL)
    s.apply(4, A.FOLD)
    for x in (5, 6, 1):
        s.apply(x, A.FOLD)
    assert analyze(s, eng, OPT).recommendation.basis is not Basis.VERIFIED


def river(eng, hero_cards, bet, rng="random", board="As 7c 2d Td 3h", pot=100.0, stack=300.0,
          rival=None):  # fmt: skip
    s = TableState(6, [Player(i, stack=stack, folded=i > 2) for i in range(1, 7)], 1)
    s.board, s.collected, s.hero, s.to_act = parse_cards(board), pot, 1, 1
    s.player(1).cards = tuple(parse_cards(hero_cards))
    s.player(2).bet = s.player(2).committed = bet
    s.player(2).stack = stack if rival is None else rival
    s.min_raise = max(1.0, bet)
    s.range_overrides[2] = rng
    return analyze(s, eng, OPT)


def test_river_decisions(eng):
    # Nuts: hay que meter fichas; aire contra un rango de sets: retirarse.
    assert river(eng, "Ah Ad", 50).recommendation.action in (A.RAISE, A.ALL_IN)
    assert river(eng, "5h 6h", 100, "AA,77,TT").recommendation.action is A.FOLD
    # Bluff-catcher con precio exacto: 6 combos de valor y 12 de farol -> 66.7 % de equity.
    a = river(eng, "Kh Kd", 100, "77:1,33:1,QJs")
    ev = {o.action: o.ev for o in a.recommendation.options}
    eq = a.seats[1].equity
    assert ev[A.CALL] == pytest.approx(eq * 300 - 100)
    assert a.recommendation.action is A.CALL


def test_color_is_not_the_decision(eng):
    """Poca probabilidad de ganar puede ser un CALL correcto por el precio."""
    a = river(eng, "Kh Kd", 5, "AK,AQ,AJ,QJs,KQs", pot=200)
    assert a.seats[1].win < 0.4 and a.recommendation.action is A.CALL


def test_rake_reduces_ev(eng):
    import dataclasses

    s = parse_text(THREE_WAY_ALLIN)[0][0]
    st = [x for x in s.steps if x.to_act == 1][-1]
    a = analyze(st, eng, OPT)
    b = analyze(st, eng, dataclasses.replace(OPT, rake=Rake(0.05, 20)))
    call = lambda an: next(o.ev for o in an.recommendation.options if o.to > 0)  # noqa: E731
    assert call(b) < call(a)


def test_every_step_is_legal_and_explained(eng):
    hands, _ = parse_text(CASH_6MAX + "\n\n" + THREE_WAY_ALLIN)
    seen = 0
    for h in hands:
        for s in h.steps:
            a = analyze(s, eng, OPT)
            if s.to_act != s.hero:
                assert a.recommendation is None
                continue
            r = a.recommendation
            assert s.is_legal(s.hero, r.action, r.to)
            assert explain.brief(a, s.hero) and explain.advanced(a, s.hero)
            seen += 1
    assert seen == 7


def test_never_peeks_at_hidden_cards(eng):
    """El rango rival no depende de sus cartas aunque el historial las muestre luego."""
    h = parse_text(CASH_6MAX)[0][0]
    s = next(x for x in h.steps if x.to_act == s_hero(h) and len(x.board) == 5)
    before = villains.estimate(s, 6).weights
    s.player(6).cards = tuple(parse_cards("Qd Jd"))
    s.player(6).revealed = False
    assert np.array_equal(before, villains.estimate(s, 6).weights)
    a = analyze(s, eng, OPT)
    assert not a.seats[6].known
    end = analyze(h.steps[-1], eng, OPT)
    assert end.seats[6].known and end.seats[3].win == 1


def s_hero(h):
    return h.steps[0].hero


def test_blocked_on_missing_data(eng):
    s = game()
    s.player(1).cards = None
    with pytest.raises(AnalysisBlocked):
        analyze(s, eng, OPT)
    s = game()
    s.collected = None
    a = analyze(s, eng, OPT)
    assert a.recommendation is None and "bote" in a.warnings[0]
    s = game()
    s.player(4).stack = None
    a = analyze(s, eng, OPT)
    assert a.recommendation is None and "fichas desconocidas" in a.warnings[0]
    s = game()
    s.range_overrides[2] = "zzz"
    with pytest.raises(AnalysisBlocked):
        analyze(s, eng, OPT)


def test_villain_ranges_react_to_actions():
    s = game(6, hero=1)
    s.apply(4, A.RAISE, 2.5)
    utg = villains.estimate(s, 4)
    assert utg.fraction == pytest.approx(0.175, abs=0.005)
    s.apply(5, A.RAISE, 8)
    assert villains.estimate(s, 5).fraction < 0.08
    assert villains.estimate(s, 2).fraction == 1
    loose = villains.estimate(s, 4, "suelto")
    assert loose.fraction > utg.fraction


def test_narrowing_prefers_strong_hands():
    board = parse_cards("As 7c 2d")
    w = rg.remove_cards(np.ones(rg.N_COMBOS), board)
    n = villains.narrow(w, board, A.RAISE, 1.0)
    i = lambda t: rg.combo_index(*parse_cards(t))  # noqa: E731
    assert n[i("7h 7d")] == 1 and n[i("Kh 4c")] < 0.2


def test_explanations_only_use_computed_numbers(eng):
    a = river(eng, "5h 6h", 100, "AA,77,TT")
    text = explain.brief(a, 1)
    allowed = {round(100 * a.seats[1].equity), round(100 * a.break_even)}
    assert {int(x) for x in re.findall(r"\d+", text)} <= allowed


def test_pot_odds_when_covered(eng):
    """Rival apuesta 100 pero el usuario solo tiene 40: solo cuenta lo que puede ganar."""
    s = TableState(6, [Player(i, stack=100.0, folded=i > 2) for i in range(1, 7)], 1)
    s.board, s.collected, s.hero, s.to_act = parse_cards("As 7c 2d Td 3h"), 60.0, 1, 1
    s.player(1).cards = tuple(parse_cards("Ah Kd"))
    s.player(1).stack = 40.0
    s.player(2).bet = s.player(2).committed = 100.0
    a = analyze(s, eng, OPT)
    assert a.pot_odds == pytest.approx(40 / 140)


def test_no_hopeless_bluff_multiway(eng):
    """AK sin conectar contra ocho rivales: nada de faroles."""
    s = TableState(9, [Player(i, stack=100.0) for i in range(1, 10)], 1)
    s.board, s.collected, s.hero, s.to_act = parse_cards("2d 7h Qc"), 9.0, 1, 1
    s.player(1).cards = tuple(parse_cards("Ah Kd"))
    a = analyze(s, eng, OPT)
    assert a.seats[1].win < 0.15 and a.recommendation.action is A.CHECK


def test_fold_frequency_uses_what_the_rival_can_lose(eng):
    """Tener 300 BB no hace que un rival con 3 BB se retire casi siempre."""
    a = river(eng, "8h 6h", 0.0, rival=3.0)
    assert a.recommendation.action is A.CHECK
    bets = [o.ev for o in a.recommendation.options if o.action is not A.CHECK]
    assert bets and max(bets) < 0.2 * 100  # antes ~75: «se retira casi siempre»


def test_no_airball_raise_against_a_bet(eng):
    r = river(eng, "8h 6d", 60.0).recommendation
    assert r.action is A.FOLD


def test_cheap_blind_and_heads_up_button_are_not_overfolded(eng):
    sb = game(6, hero=2, cards="Th 8d", button=1)
    for i in (4, 5, 6, 1):
        sb.apply(i, A.FOLD)
    a = analyze(sb, eng, OPT)
    assert a.recommendation.action is A.CALL
    assert explain.brief(a, 2).startswith("No es mano para subir")
    trash = game(6, hero=2, cards="7h 2d", button=1)
    for i in (4, 5, 6, 1):
        trash.apply(i, A.FOLD)
    assert analyze(trash, eng, OPT).recommendation.action is A.FOLD
    hu = game(2, hero=1, cards="Qh 5h", button=1)
    assert analyze(hu, eng, OPT).recommendation.action is A.RAISE
