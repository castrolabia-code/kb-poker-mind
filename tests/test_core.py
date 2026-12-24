import itertools
import random

import numpy as np
import pytest

from kbpoker.core import evaluator as ev
from kbpoker.core.cards import CardError, parse_cards, pretty
from kbpoker.core.history import parse_text
from kbpoker.core.state import Action, Player, StateError, TableState
from tests.hands import CASH_6MAX, THREE_WAY_ALLIN, UNFINISHED

A = Action


def sc(t):
    return ev.score(parse_cards(t))


@pytest.mark.parametrize(
    "cards,cat",
    [
        ("Ah Kh Qh Jh Th 2c 3d", "Escalera de color"),
        ("5h 4h 3h 2h Ah Kc Kd", "Escalera de color"),
        ("9c 9d 9h 9s Kc 2d 3h", "Póker"),
        ("9c 9d 9h Ks Kc 2d 2h", "Full"),
        ("9c 9d 9h Ks Kc Kd 2h", "Full"),
        ("Ah 9h 7h 4h 2h Kc Kd", "Color"),
        ("Ac 2d 3h 4s 5c Kd Kh", "Escalera"),
        ("7c 7d 7h 2s 4c 9d Jh", "Trío"),
        ("7c 7d 2h 2s 4c 4d Jh", "Doble pareja"),
        ("7c 7d 2h 3s 4c 9d Jh", "Pareja"),
        ("Qc 7d 2h 3s 4c 9d Jh", "Carta alta"),
        ("Qc Kd Ah 2s 3c 9d 8h", "Carta alta"),
    ],
)
def test_categories(cards, cat):
    assert ev.category(sc(cards)) == cat


def test_ordering_and_ties():
    assert sc("Ac Ad Kh Ks Qc 2d 3h") > sc("Ac Ad Kh Ks Jc 2d 3h")
    # Tres parejas: el kicker es la carta más alta restante, no la tercera pareja.
    assert sc("Ac Ad Kh Ks 3c 3d Qh") > sc("Ac Ad Kh Ks Jc 3d Jh")
    # El tablero juega: empate exacto.
    b = " Th Jh Qd Kc As"
    assert sc("2c 3d" + b) == sc("4c 5d" + b)
    assert sc("6h 2h 3h 4h 5h") > sc("Ah 2h 3h 4h 5h")


def test_five_card_category_counts():
    """Frecuencias combinatorias conocidas de las 2 598 960 manos de 5 cartas."""
    combos = np.fromiter(
        itertools.chain.from_iterable(itertools.combinations(range(52), 5)), np.int64
    ).reshape(-1, 5)
    masks = ev.CARD_MASKS[combos].sum(axis=1, dtype=np.uint64)
    counts = np.bincount(ev.score_masks(masks) >> 20, minlength=9)
    assert counts.tolist() == [
        1302540, 1098240, 123552, 54912, 10200, 5108, 3744, 624, 40,
    ]  # fmt: skip
    assert len(np.unique(ev.score_masks(masks))) == 7462


def _random_hands(n, seed=1):
    rng = np.random.default_rng(seed)
    return np.argsort(rng.random((n, 52)), axis=1)[:, :7]


def test_rank7_matches_general_evaluator():
    h = _random_hands(200_000)
    keys = ev.CARD_KEYS[h].sum(axis=1, dtype=np.uint32)
    masks = ev.CARD_MASKS[h].sum(axis=1, dtype=np.uint64)
    r = ev.rank7(keys, masks)
    assert np.array_equal(ev._get_tables().levels[r], ev.score_masks(masks))


def test_against_treys():
    treys = pytest.importorskip("treys")
    e = treys.Evaluator()
    hands = _random_hands(4000, 7)
    ours = ev.score_masks(ev.CARD_MASKS[hands].sum(axis=1, dtype=np.uint64)).astype(np.int64)
    from kbpoker.core.cards import card_str

    theirs = np.array(
        [e.evaluate([], [treys.Card.new(card_str(c)) for c in h.tolist()]) for h in hands]
    )
    i, j = np.arange(0, 4000, 2), np.arange(1, 4000, 2)
    assert np.array_equal(np.sign(ours[i] - ours[j]), np.sign(theirs[j] - theirs[i]))


def test_duplicates_and_bad_cards():
    with pytest.raises(CardError):
        parse_cards("Ah Ah")
    for bad in ("Xh", "A", "1h", "Ahh"):
        with pytest.raises(CardError):
            parse_cards(bad)
    assert parse_cards("10h A♠") == parse_cards("Th As")
    assert pretty(parse_cards("Th")[0]) == "10♥"


def table(n=6, stack=100.0, button=1, **kw):
    s = TableState(n, [Player(i, f"P{i}", stack) for i in range(1, n + 1)], button, **kw)
    return s


def with_blinds(s):
    order = s.dealt_seats()
    s.post_blind(order[0], s.small_blind)
    s.post_blind(order[1], s.big_blind)
    return s


@pytest.mark.parametrize("n", [6, 7, 8, 9])
def test_positions(n):
    pos = table(n, button=3).positions()
    assert len(pos) == n and len(set(pos.values())) == n
    assert pos[3] == "BTN" and pos[4] == "SB" and pos[5] == "BB" and pos[2] == "CO"


def test_positions_skip_empty_seats():
    s = table(9, button=9)
    for i in (1, 4, 7):
        s.player(i).empty = True
    pos = s.positions()
    assert pos[2] == "SB" and pos[3] == "BB" and set(pos) == {2, 3, 5, 6, 8, 9}


def test_legal_actions():
    s = with_blinds(table())
    acts = {a.action: a for a in s.legal_actions(4)}
    assert set(acts) == {A.FOLD, A.CALL, A.RAISE, A.ALL_IN}
    assert acts[A.CALL].amount == 1 and acts[A.RAISE].amount == 2
    assert {a.action for a in s.legal_actions(3)} == {A.CHECK, A.RAISE, A.ALL_IN}
    s.apply(4, A.RAISE, 3)
    assert next(a for a in s.legal_actions(5) if a.action is A.RAISE).amount == 5
    assert not s.is_legal(5, A.CHECK) and not s.is_legal(5, A.RAISE, 4)
    assert s.is_legal(5, A.RAISE, 5)
    s.player(6).stack = 2.5
    assert {a.action for a in s.legal_actions(6)} == {A.FOLD, A.ALL_IN}
    with pytest.raises(StateError):
        s.apply(5, A.CHECK)


def test_short_allin_does_not_reopen():
    s = with_blinds(table(3, button=3))
    s.player(1).stack = 11.5
    s.apply(3, A.RAISE, 10)
    s.apply(1, A.ALL_IN, 12)
    s.apply(2, A.FOLD)
    assert {a.action for a in s.legal_actions(3)} == {A.FOLD, A.CALL}


def test_no_raise_when_rivals_all_in():
    s = with_blinds(table(3, button=3))
    s.apply(3, A.ALL_IN, 100)
    s.apply(1, A.FOLD)
    s.player(2).stack = 500
    assert {a.action for a in s.legal_actions(2)} == {A.FOLD, A.CALL}


def test_side_pots():
    s = table(4)
    for seat, c, folded in ((1, 20, False), (2, 50, False), (3, 100, False), (4, 30, True)):
        p = s.player(seat)
        p.committed, p.folded = c, folded
        p.stack = 0
    s.collected = 200
    assert [(p.amount, p.eligible) for p in s.pots()] == [
        (80, (1, 2, 3)), (70, (2, 3)), (50, (3,)),
    ]  # fmt: skip


def test_side_pots_against_pokerkit():
    pk = pytest.importorskip("pokerkit")
    rng = random.Random(3)
    for _ in range(40):
        n = rng.randint(3, 6)
        stacks = [rng.randint(5, 100) for _ in range(n)]
        g = pk.NoLimitTexasHoldem.create_state(
            (
                pk.Automation.ANTE_POSTING, pk.Automation.BET_COLLECTION,
                pk.Automation.BLIND_OR_STRADDLE_POSTING, pk.Automation.CARD_BURNING,
                pk.Automation.HOLE_DEALING,
            ), True, 0, (1, 2), 2, tuple(stacks), n,
        )  # fmt: skip
        s = TableState(n, [Player(i + 1, "", float(x)) for i, x in enumerate(stacks)], n)
        s.small_blind, s.big_blind = 1, 2
        with_blinds(s)
        while g.actor_index is not None:
            i = g.actor_index
            legal = {a.action: a for a in s.legal_actions(i + 1)}
            can_raise = g.can_complete_bet_or_raise_to()
            assert (A.RAISE in legal or A.BET in legal or
                    (A.ALL_IN in legal and stacks[i] > s.current_bet)) == can_raise  # fmt: skip
            if can_raise and rng.random() < 0.6:
                assert g.min_completion_betting_or_raising_to_amount == min(
                    stacks[i], s.current_bet + s.min_raise
                )
                g.complete_bet_or_raise_to(stacks[i])
                s.apply(i + 1, A.ALL_IN, stacks[i])
            elif rng.random() < 0.3 and g.can_fold():
                g.fold()
                s.apply(i + 1, A.FOLD)
            else:
                g.check_or_call()
                to = min(stacks[i], s.current_bet)
                s.apply(i + 1, A.CHECK if to == s.player(i + 1).bet else A.CALL, to)
        ours = [(round(p.amount), tuple(x - 1 for x in p.eligible)) for p in s.pots()]
        # PokerKit devuelve antes la apuesta no igualada: es nuestro bote de un solo jugador.
        ours = [p for p in ours if len(p[1]) > 1]
        theirs = [(p.amount, tuple(p.player_indices)) for p in g.pots if len(p.player_indices) > 1]
        assert ours == theirs


def test_incomplete_information():
    s = table()
    s.hero = 1
    assert any("cartas del usuario" in p for p in s.problems())
    s.player(1).cards = tuple(parse_cards("Ah Kd"))
    assert s.problems() == []
    s.board = parse_cards("Ah 2c")
    probs = " ".join(s.problems())
    assert "duplicada" in probs and "comunitarias" in probs
    s.collected = None
    assert s.pot is None and s.spr(1) is None
    s.player(2).stack = None
    assert s.effective_stack(1) is None


def test_history_replay():
    hands, errors = parse_text(CASH_6MAX + "\n\n" + THREE_WAY_ALLIN)
    assert errors == [] and len(hands) == 2
    h = hands[0]
    mine = [s for s in h.steps if s.to_act == 3]
    assert [round(s.pot, 2) for s in mine] == [0.4, 2.25, 3.73, 6.23, 8.73]
    assert mine[0].positions()[3] == "BB"
    assert not mine[-1].player(6).revealed and mine[-1].player(6).cards is None
    end = h.steps[-1]
    assert end.finished and end.player(6).cards and round(end.pot, 2) == 8.73
    w = hands[1].steps[-1]
    assert [(p.amount, p.eligible) for p in w.pots()] == [(180, (1, 2, 5)), (280, (1, 5))]


def test_unfinished_hand_rejected():
    hands, errors = parse_text(UNFINISHED)
    assert not hands and "no está terminada" in errors[0]


def test_garbage_history():
    assert parse_text("hola")[1]
    hands, errors = parse_text(CASH_6MAX.replace("[As 7c 2d]\nHero", "[As 7c As]\nHero"))
    assert not hands and errors
