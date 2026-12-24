import time
import tracemalloc

import numpy as np
import pytest

from kbpoker.core.cards import CardError, parse_cards
from kbpoker.stats import metrics as mt
from kbpoker.stats import ranges as rg
from kbpoker.stats.equity import (
    BUDGETS,
    Cancelled,
    CancelToken,
    EquityEngine,
    EquityRequest,
    Precision,
    _Acc,
    _Sampler,
    _try_exact,
    equity_vs_combos,
)  # fmt: skip

H = lambda t: rg.single(parse_cards(t))  # noqa: E731
B = parse_cards
ANY = np.ones(rg.N_COMBOS)


@pytest.fixture
def eng():
    return EquityEngine()


def test_exact_known_preflop(eng):
    """AA contra KK: equity publicada ≈ 81.95 % (media sobre palos)."""
    r = eng.compute(EquityRequest([H("Ah As"), H("Kd Kc")]), Precision.PRECISE)
    a, k = r.players
    assert r.exact and r.samples == 1712304
    assert a.equity == pytest.approx(0.8195, abs=0.01)
    assert a.equity + k.equity == pytest.approx(1)
    assert a.win + a.tie + a.lose == pytest.approx(1)
    assert a.tie == pytest.approx(k.tie) and a.win == pytest.approx(k.lose)


def test_exact_flop_brute_force(eng):
    """Comparación contra una enumeración escalar independiente."""
    from itertools import combinations

    from kbpoker.core.evaluator import score

    h1, h2, b = B("Ah Kh"), B("Qs Qd"), B("Qh 7h 2c")
    deck = [c for c in range(52) if c not in {*h1, *h2, *b}]
    w = t = n = 0
    for x in combinations(deck, 2):
        s1, s2 = score([*h1, *b, *x]), score([*h2, *b, *x])
        w, t, n = w + (s1 > s2), t + (s1 == s2), n + 1
    r = eng.compute(EquityRequest([H("Ah Kh"), H("Qs Qd")], b), Precision.FAST)
    assert r.exact and r.samples == n == 990
    assert r.players[0].win == pytest.approx(w / n)
    assert r.players[0].tie == pytest.approx(t / n)


def test_board_plays_tie(eng):
    r = eng.compute(EquityRequest([H("2c 3d"), H("4c 5d"), H("2h 3s")], B("Th Jh Qd Kc As")))
    for p in r.players:
        assert (p.win, p.tie) == (0, 1) and p.equity == pytest.approx(1 / 3)


def _mc(req, samples=600_000):
    req.prepare()
    s = _Sampler(req)
    acc = _Acc(len(req.ranges), req.pots)
    for seq in np.random.SeedSequence(42).spawn(samples // 16384):
        acc.merge(s.batch(seq, 16384, CancelToken()))
    return acc.result(False)


@pytest.mark.parametrize(
    "ranges,board",
    [
        (["Ah Kh", "Qs Qd"], "Qh 7h 2c"),
        (["Ah Kh", "22+, ATs+, KQs, AJo+"], "Kc 7h 2c"),
        (["Jh Th", "TT+, AK", "random"], "9h 8c 2d 3s"),
        (["As Ks", "AA:0.5, QQ, AKo"], "2c 7d 9h Tc 3s"),
    ],
)
def test_monte_carlo_agrees_with_exact(ranges, board):
    ws = [rg.parse_range(r) if ("+" in r or "," in r or r == "random") else H(r) for r in ranges]
    req = EquityRequest(ws, B(board))
    req.prepare()
    exact = _try_exact(req, BUDGETS[Precision.PRECISE], CancelToken()).result(True)
    for e, m in zip(exact, _mc(req), strict=True):
        assert abs(e.equity - m.equity) < 4.5 * m.se
        assert abs(e.win - m.win) < 4.5 * m.win_se


def test_correlated_ranges_unbiased():
    """Rangos muy solapados: el rechazo debe respetar la distribución conjunta."""
    r = rg.parse_range("AA, KK, AKs")
    req = EquityRequest([r, r, r], B("Kc 7d 2h 5s 9c"))
    req.prepare()
    exact = _try_exact(req, BUDGETS[Precision.PRECISE], CancelToken()).result(True)
    for e, m in zip(exact, _mc(req, 300_000), strict=True):
        assert abs(e.equity - m.equity) < 4.5 * m.se


def test_uncertainty_is_calibrated(eng):
    """El IC95 debe contener el valor exacto ~95 % de las veces."""
    req = EquityRequest([H("Ah Kd"), rg.parse_range("22+, A2s+, KTs+")], B("As 7c 2d"))
    req.prepare()
    truth = _try_exact(req, BUDGETS[Precision.PRECISE], CancelToken()).result(True)[0].equity
    s, hits = _Sampler(req), 0
    for seq in np.random.SeedSequence(5).spawn(200):
        a = _Acc(2, ())
        a.merge(s.batch(seq, 2000, CancelToken()))
        p = a.result(False)[0]
        hits += abs(p.equity - truth) <= p.margin95
    assert 0.90 <= hits / 200 <= 0.99


@pytest.mark.parametrize("n", [2, 6, 7, 8, 9])
def test_player_counts(eng, n):
    r = eng.compute(EquityRequest([H("Ah As")] + [ANY] * (n - 1), seed=1), Precision.FAST)
    assert len(r.players) == n
    assert sum(p.equity for p in r.players) == pytest.approx(1)
    # Valores conocidos de AA contra n-1 manos aleatorias.
    known = {2: 0.852, 6: 0.492, 7: 0.436, 8: 0.387, 9: 0.347}[n]
    assert r.players[0].equity == pytest.approx(known, abs=0.012)


def test_seed_reproducible():
    req = lambda: EquityRequest([H("Ah Ks"), ANY, ANY], seed=99)  # noqa: E731
    a = EquityEngine(threads=1).compute(req(), Precision.FAST)
    b = EquityEngine(threads=4).compute(req(), Precision.FAST)
    assert a.players == b.players and not a.exact


def test_side_pot_equity(eng):
    """El corto solo compite por el bote principal."""
    board = B("2c 7d 9h 3s Kd")
    pots = [(180.0, (0, 1, 2)), (280.0, (0, 2))]
    r = eng.compute(EquityRequest([H("Qs Qh"), H("Ac Ks"), H("Jc Jd")], board, pots=pots))
    assert [round(p.equity * 460) for p in r.players] == [280, 180, 0]
    assert [p.win for p in r.players] == [0, 1, 0]


def test_duplicate_cards_rejected(eng):
    for rs, b in [
        ([H("Ah Kh"), H("Ah Qd")], ""),
        ([H("Ah Kh"), H("Qs Qd")], "Ah 2c 3c"),
        ([H("Ah Ad"), rg.parse_range("AA")], "As 2c 3c"),
    ]:
        with pytest.raises(CardError):
            eng.compute(EquityRequest(rs, B(b)))
    with pytest.raises(CardError):
        eng.compute(EquityRequest([H("Ah Kh"), ANY], [5, 5, 6]))
    with pytest.raises(CardError):
        eng.compute(EquityRequest([H("Ah Kh"), ANY], B("2c 3c")))


def test_cancellation(eng):
    """Cancelado a mitad del cálculo: se interrumpe enseguida y no deja nada en caché."""

    class Tok(CancelToken):
        checks = 0
        at = 0.0

        def check(self):
            self.checks += 1
            if self.checks == 4:
                self.at = time.perf_counter()
                self.cancel()
            super().check()

    tok = Tok()
    req = EquityRequest([H("7h 2d")] + [ANY] * 8)
    with pytest.raises(Cancelled):
        eng.compute(req, Precision.PRECISE, tok)
    assert tok.at and time.perf_counter() - tok.at < 0.5
    assert not eng.compute(req, Precision.PRECISE).cached


def test_cache(eng):
    req = EquityRequest([H("Ah Kd"), ANY], B("As 7c 2d"))
    a = eng.compute(req)
    b = eng.compute(req)
    assert b.cached and not a.cached and a.players == b.players


def test_memory_bounded(eng):
    eng.compute(EquityRequest([H("Ah Kd"), ANY]), Precision.FAST)
    tracemalloc.start()
    for i in range(12):
        eng.compute(EquityRequest([H("Ah Kd")] + [ANY] * 5, seed=i), Precision.BALANCED)
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 200e6 and current < 20e6


def test_equity_vs_combos_consistent(eng):
    hero, board = B("Ah Kd"), B("As 7c 2d")
    w = rg.parse_range("22+, A9s+")
    idx, eq = equity_vs_combos(hero, w, board)
    r = eng.compute(EquityRequest([rg.single(hero), w], board), Precision.BALANCED)
    assert r.exact and np.average(eq, weights=w[idx]) == pytest.approx(r.players[0].equity)


@pytest.mark.parametrize(
    "text,n",
    [
        ("AA", 6), ("AKs", 4), ("AKo", 12), ("AK", 16), ("22+", 78), ("ATs+", 16),
        ("T9s-T6s", 16), ("99-66", 24), ("random", 1326), ("KQo, AA", 18),
    ],
)  # fmt: skip
def test_range_parser(text, n):
    assert rg.parse_range(text).sum() == n


def test_range_parser_weights_and_errors():
    assert rg.parse_range("AA:0.5").sum() == 3
    assert rg.parse_range("15%").sum() == pytest.approx(0.15 * 1326)
    for bad in ("", "AXs", "AAs", "KQs-J9s", "120%", "AA:3", "hola"):
        with pytest.raises(rg.RangeError):
            rg.parse_range(bad)


def test_pot_odds_and_ev():
    assert mt.pot_odds(50, 150) == 0.25
    assert mt.pot_odds(0, 100) == 0
    assert mt.ev_call(0.25, 50, 150) == 0
    assert mt.ev_call(0.40, 50, 150) == pytest.approx(30)
    rake = mt.Rake(0.05, 3)
    assert rake.take(40) == 2 and rake.take(1000) == 3 and rake.take(1000, False) == 0
    be = mt.break_even_equity(50, 150, rake)
    assert be > 0.25 and mt.ev_call(be, 50, 150, rake) == pytest.approx(0)
    with pytest.raises(ValueError):
        mt.pot_odds(-1, 10)


def test_draws():
    d = mt.draws(B("Ah Kh"), B("Qh 7h 2c"))
    flush = d.by_category["Color"]
    assert len(flush) == 9
    # 9 de color + 6 de pareja (3 ases, 3 reyes)
    assert len(d.outs) == 15 and d.next_card == pytest.approx(15 / 47)
    t = mt.draws(B("Jh Tc"), B("9h 8c 2d 3s"))
    assert len(t.by_category["Escalera"]) == 8
    assert t.by_river == t.next_card == pytest.approx(14 / 46)
    assert mt.draws(B("Ah Kh"), []) is None


def test_draw_ignores_shared_improvement():
    # Doblar una carta de la mesa no es un out propio.
    d = mt.draws(B("Ah Kh"), B("Qs 7d 2c"))
    ranks = {c >> 2 for c in d.outs}
    assert ranks == {12, 11}


def test_push_fold_solution_quality():
    t = rg.preflop_tables()
    assert t["pf_exploit"].max() < 1e-3
    e = t["equity"]
    assert np.allclose(e + e.T, 1, atol=1e-5)
    c = rg.class_index
    assert e[c("AA"), c("KK")] == pytest.approx(0.8195, abs=0.01)
    assert e[c("AKs"), c("QQ")] == pytest.approx(0.4605, abs=0.01)


def test_format_amount():
    assert mt.format_amount(2.5, "bb", 0.5) == "5 BB"
    assert mt.format_amount(1234.5, "fichas", 1, "$") == "$1,234.50"
    assert mt.format_amount(None, "bb", 1) == "?"
