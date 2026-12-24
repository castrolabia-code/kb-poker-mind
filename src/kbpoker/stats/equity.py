"""Equity multijugador: enumeración exacta cuando es viable y Monte Carlo si no.

Definiciones (no son intercambiables):

* win    P(tener en solitario la mejor mano entre todos los que llegan al final)
* tie    P(compartir la mejor mano)
* lose   1 − win − tie
* equity participación esperada en el bote; con botes secundarios se ponderan
         según su importe y según quién tiene derecho a cada uno
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from enum import StrEnum
from itertools import combinations

import numpy as np

from kbpoker.core.cards import CardError, check_unique
from kbpoker.core.evaluator import CARD_KEYS, CARD_MASKS, rank7

from .ranges import COMBO_KEYS, COMBO_MASKS, COMBOS, remove_cards


class Precision(StrEnum):
    FAST = "rapido"
    BALANCED = "equilibrado"
    PRECISE = "preciso"
    AUTO = "auto"


@dataclass(frozen=True)
class Budget:
    exact_evals: int  # coste máximo (evaluaciones) para enumerar
    max_samples: int
    target_se: float  # error estándar objetivo de la equity
    max_seconds: float


BUDGETS = {
    Precision.FAST: Budget(1_500_000, 40_000, 0.005, 0.4),
    Precision.BALANCED: Budget(8_000_000, 250_000, 0.0015, 1.5),
    Precision.PRECISE: Budget(60_000_000, 3_000_000, 0.0005, 10.0),
}

BATCH = 16_384
Z95 = 1.959964


class Cancelled(Exception):
    pass


class CancelToken:
    def __init__(self) -> None:
        self._e = threading.Event()

    def cancel(self) -> None:
        self._e.set()

    @property
    def cancelled(self) -> bool:
        return self._e.is_set()

    def check(self) -> None:
        if self._e.is_set():
            raise Cancelled


@dataclass
class PlayerEquity:
    win: float
    tie: float
    equity: float
    se: float  # error estándar de la equity (0 si el cálculo es exacto)
    win_se: float = 0.0

    @property
    def lose(self) -> float:
        return max(0.0, 1.0 - self.win - self.tie)

    @property
    def margin95(self) -> float:
        return Z95 * self.se


@dataclass
class EquityResult:
    players: list[PlayerEquity]
    exact: bool
    samples: int
    seconds: float
    cached: bool = False


@dataclass
class EquityRequest:
    """`ranges[i]` son pesos (1326,) por jugador; una mano conocida es un rango de 1."""

    ranges: Sequence[np.ndarray]
    board: Sequence[int] = ()
    dead: Sequence[int] = ()
    # Botes como (importe, índices de jugadores con derecho). Vacío = un único bote.
    pots: Sequence[tuple[float, tuple[int, ...]]] = ()
    seed: int | None = None
    _clean: list[np.ndarray] = field(default_factory=list, repr=False)

    def prepare(self) -> None:
        if not 2 <= len(self.ranges) <= 9:
            raise ValueError("Se requieren entre 2 y 9 jugadores")
        if len(self.board) not in (0, 3, 4, 5):
            raise CardError("La mesa debe tener 0, 3, 4 o 5 cartas")
        check_unique([*self.board, *self.dead])
        self._clean = [remove_cards(w, [*self.board, *self.dead]) for w in self.ranges]
        if any(w.sum() <= 0 for w in self._clean):
            raise CardError("Un rango queda vacío con las cartas conocidas (¿carta duplicada?)")

    def key(self) -> tuple:
        return (
            tuple(w.astype(np.float32).tobytes() for w in self._clean),
            tuple(sorted(self.board)),
            tuple(sorted(self.dead)),
            tuple((round(a, 4), e) for a, e in self.pots),
        )


class _Acc:
    """Acumulador ponderado de victorias, empates y participación en el bote."""

    def __init__(self, n: int, pots: Sequence[tuple[float, tuple[int, ...]]]) -> None:
        self.n = n
        self.w = 0.0
        self.count = 0
        self.win = np.zeros(n)
        self.tie = np.zeros(n)
        self.eq = np.zeros(n)
        self.eq2 = np.zeros(n)
        total = sum(a for a, _ in pots)
        self.pots = [(a / total, e) for a, e in pots if a > 0] if total > 0 else []
        if len(self.pots) == 1 and len(self.pots[0][1]) == n:
            self.pots = []

    def add(self, ranks: np.ndarray, weight: np.ndarray | None = None) -> None:
        """ranks: (n_jugadores, N)."""
        best = ranks.max(axis=0)
        is_best = ranks == best
        k = is_best.sum(axis=0)
        w = np.ones(ranks.shape[1]) if weight is None else weight
        self.w += float(w.sum())
        self.count += ranks.shape[1]
        solo = np.where(k == 1, w, 0.0)
        self.win += is_best @ solo
        self.tie += is_best @ (w - solo)
        if self.pots:
            share = np.zeros(ranks.shape)
            for frac, elig in self.pots:
                e = list(elig)
                sub = ranks[e]
                b = sub == sub.max(axis=0)
                share[e] += frac * b / b.sum(axis=0)
        else:
            share = is_best / k
        self.eq += share @ w
        self.eq2 += (share * share) @ w

    def merge(self, o: _Acc) -> None:
        self.w += o.w
        self.count += o.count
        self.win += o.win
        self.tie += o.tie
        self.eq += o.eq
        self.eq2 += o.eq2

    def max_se(self) -> float:
        if self.count < 2:
            return math.inf
        m = self.eq / self.w
        return float(np.sqrt(np.maximum(self.eq2 / self.w - m * m, 0) / self.count).max())

    def result(self, exact: bool) -> list[PlayerEquity]:
        out = []
        for i in range(self.n):
            win, tie, eq = (float(x[i] / self.w) for x in (self.win, self.tie, self.eq))
            se = win_se = 0.0
            if not exact:
                # Cota inferior 1/n: con 0 aciertos la varianza muestral es 0, no la real.
                floor = 1.0 / self.count
                se = max(floor, math.sqrt(max(self.eq2[i] / self.w - eq * eq, 0) / self.count))
                win_se = max(floor, math.sqrt(max(win * (1 - win), 0) / self.count))
            out.append(PlayerEquity(win, tie, eq, se, win_se))
        return out


def _boards(known: Sequence[int], used: Sequence[int]) -> tuple[np.ndarray, np.ndarray]:
    """Claves y máscaras de todas las mesas completas posibles."""
    need = 5 - len(known)
    deck = [c for c in range(52) if c not in set(used)]
    base_k = np.uint32(sum(int(CARD_KEYS[c]) for c in known))
    base_m = np.uint64(sum(int(CARD_MASKS[c]) for c in known))
    if need == 0:
        return np.array([base_k], np.uint32), np.array([base_m], np.uint64)
    n = math.comb(len(deck), need)
    idx = np.fromiter(
        (c for combo in combinations(deck, need) for c in combo), np.int8, count=n * need
    ).reshape(n, need)
    keys = np.full(n, base_k, np.uint32)
    masks = np.full(n, base_m, np.uint64)
    for j in range(need):
        keys += CARD_KEYS[idx[:, j]]
        masks |= CARD_MASKS[idx[:, j]]
    return keys, masks


def _joint(supports: list[np.ndarray], ranges: list[np.ndarray], limit: int):
    """Asignaciones conjuntas sin colisiones: (jugador -> posición en su soporte), pesos."""
    pos = np.arange(len(supports[0]))[None, :]
    mask = COMBO_MASKS[supports[0]]
    weight = ranges[0][supports[0]]
    for p in range(1, len(supports)):
        if len(mask) * len(supports[p]) > limit * 4:
            return None
        cm = COMBO_MASKS[supports[p]]
        a, b = np.nonzero((mask[:, None] & cm[None, :]) == 0)
        pos = np.vstack([pos[:, a], b[None, :]])
        mask = mask[a] | cm[b]
        weight = weight[a] * ranges[p][supports[p]][b]
    return pos, mask, weight


def _try_exact(req: EquityRequest, budget: Budget, token: CancelToken) -> _Acc | None:
    ranges = req._clean
    n = len(ranges)
    supports = [np.nonzero(w > 0)[0] for w in ranges]
    need = 5 - len(req.board)
    fixed = [i for i, s in enumerate(supports) if len(s) == 1]
    used = [*req.board, *req.dead]
    for i in fixed:
        used += COMBOS[supports[i][0]].tolist()
    if len(set(used)) != len(used):
        raise CardError("Carta duplicada entre jugadores")
    n_boards = math.comb(52 - len(used), need)
    est = float(n_boards)
    for s in supports:
        est *= len(s)
    # Coste = mesas × asignaciones × jugadores.
    if est * n > budget.exact_evals * 4:
        return None
    joint = _joint(supports, ranges, budget.exact_evals)
    if joint is None:
        return None
    pos, jmask, jw = joint
    if len(jw) == 0:
        raise CardError("Los rangos son incompatibles entre sí")
    if len(jw) * n_boards * n > budget.exact_evals:
        return None
    token.check()
    bk, bm = _boards(req.board, used)
    base = np.uint64(sum(int(CARD_MASKS[c]) for c in req.board))
    acc = _Acc(n, req.pots)
    step = max(1, 400_000 // len(jw))
    for lo in range(0, len(bk), step):
        token.check()
        k, m = bk[lo : lo + step], bm[lo : lo + step]
        table = [
            rank7(COMBO_KEYS[s][:, None] + k[None, :], COMBO_MASKS[s][:, None] | m[None, :])
            for s in supports
        ]
        ranks = np.stack([table[p][pos[p]].ravel() for p in range(n)])
        ok = (jmask[:, None] & (m ^ base)[None, :]) == 0
        acc.add(ranks, np.where(ok, jw[:, None], 0.0).ravel())
    acc.count = int(len(jw) * len(bk))
    return acc


class _Sampler:
    """Muestreo conjunto correcto: se rechaza la muestra completa si hay colisión.

    Rechazar solo al jugador en conflicto sesgaría la distribución conjunta. Los
    jugadores con rango uniforme sobre todas las manos se reparten directamente
    del mazo restante, lo que es equivalente y evita rechazos.
    """

    def __init__(self, req: EquityRequest) -> None:
        self.n = len(req._clean)
        self.board_n = len(req.board)
        self.used = np.uint64(0)
        for c in [*req.board, *req.dead]:
            self.used |= CARD_MASKS[c]
        self.board_key = np.uint32(sum(int(CARD_KEYS[c]) for c in req.board))
        self.board_mask = np.uint64(sum(int(CARD_MASKS[c]) for c in req.board))
        self.pots = req.pots
        alive = remove_cards(np.ones(len(COMBOS)), [*req.board, *req.dead]) > 0
        self.fixed: list[tuple[int, int]] = []
        self.ranged: list[tuple[int, np.ndarray, np.ndarray]] = []
        self.free: list[int] = []
        for i, w in enumerate(req._clean):
            nz = np.nonzero(w)[0]
            if len(nz) == 1:
                self.fixed.append((i, int(nz[0])))
                self.used |= COMBO_MASKS[nz[0]]
            elif np.ptp(w[alive]) == 0:
                self.free.append(i)
            else:
                self.ranged.append((i, nz, w))
        cdfs = []
        for i, nz, w in self.ranged:
            nz = nz[(COMBO_MASKS[nz] & self.used) == 0]
            if not len(nz):
                raise CardError("Los rangos son incompatibles entre sí")
            c = np.cumsum(w[nz])
            cdfs.append((i, nz, c / c[-1]))
        self.ranged = cdfs

    def _draw(self, rng: np.random.Generator, mask: np.ndarray) -> np.ndarray:
        """Una carta uniforme no usada por muestra; actualiza `mask`."""
        c = rng.integers(0, 52, len(mask))
        bad = np.nonzero(mask & CARD_MASKS[c])[0]
        while len(bad):
            c[bad] = rng.integers(0, 52, len(bad))
            bad = bad[(mask[bad] & CARD_MASKS[c[bad]]) != 0]
        mask |= CARD_MASKS[c]
        return c

    def batch(self, seed: np.random.SeedSequence, size: int, token: CancelToken) -> _Acc:
        rng = np.random.Generator(np.random.PCG64(seed))
        acc = _Acc(self.n, self.pots)
        got = tried = 0
        while got < size:
            token.check()
            m = np.full(size, self.used, np.uint64)
            ok = np.ones(size, bool)
            picks = []
            for i, nz, cdf in self.ranged:
                combo = nz[
                    np.searchsorted(cdf, rng.random(size), side="right").clip(0, len(nz) - 1)
                ]
                cm = COMBO_MASKS[combo]
                ok &= (m & cm) == 0
                m |= cm
                picks.append((i, combo))
            tried += size
            sel = np.nonzero(ok)[0]
            if len(sel) == 0:
                if tried >= 200 * size:
                    raise CardError("Los rangos son prácticamente incompatibles entre sí")
                continue
            m = m[sel]
            keys = np.zeros((self.n, len(sel)), np.uint32)
            masks = np.zeros((self.n, len(sel)), np.uint64)
            for i, combo in self.fixed:
                keys[i], masks[i] = COMBO_KEYS[combo], COMBO_MASKS[combo]
            for i, combo in picks:
                keys[i], masks[i] = COMBO_KEYS[combo[sel]], COMBO_MASKS[combo[sel]]
            for i in self.free:
                a, b = self._draw(rng, m), self._draw(rng, m)
                keys[i] = CARD_KEYS[a] + CARD_KEYS[b]
                masks[i] = CARD_MASKS[a] | CARD_MASKS[b]
            bk = np.full(len(sel), self.board_key, np.uint32)
            bm = np.full(len(sel), self.board_mask, np.uint64)
            for _ in range(5 - self.board_n):
                c = self._draw(rng, m)
                bk += CARD_KEYS[c]
                bm |= CARD_MASKS[c]
            acc.add(rank7(keys + bk, masks | bm))
            got += len(sel)
        return acc


def default_threads() -> int:
    return max(1, min(4, (os.cpu_count() or 2) - 1))


class EquityEngine:
    """Motor con caché LRU en memoria y número limitado de hilos."""

    def __init__(self, threads: int | None = None, cache_size: int = 256) -> None:
        self.threads = threads or default_threads()
        self._cache: OrderedDict[tuple, EquityResult] = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()
        self._speed: float | None = None  # muestras·jugador por segundo (modo auto)

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def _auto_budget(self, req: EquityRequest) -> Budget:
        """Ajusta el esfuerzo a la velocidad medida en este equipo y a los jugadores."""
        if self._speed is None:
            probe = _Sampler(req)
            t0 = time.perf_counter()
            probe.batch(np.random.SeedSequence(1), BATCH // 2, CancelToken())
            t0 = time.perf_counter()  # la primera pasada incluye construir tablas
            probe.batch(np.random.SeedSequence(1), BATCH // 2, CancelToken())
            self._speed = BATCH // 2 * probe.n / max(time.perf_counter() - t0, 1e-6)
        seconds = 0.8
        capacity = self._speed * seconds * self.threads / len(req.ranges)
        samples = int(min(max(capacity, 20_000), 1_000_000))
        exact = int(min(max(self._speed * 0.6, 1_000_000), 20_000_000))
        return Budget(exact, samples, 0.0015, seconds)

    def compute(
        self,
        req: EquityRequest,
        precision: Precision = Precision.AUTO,
        token: CancelToken | None = None,
    ) -> EquityResult:
        token = token or CancelToken()
        t0 = time.perf_counter()
        req.prepare()
        key = (req.key(), precision, req.seed)
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
                return EquityResult(hit.players, hit.exact, hit.samples, 0.0, cached=True)
        token.check()
        budget = self._auto_budget(req) if precision is Precision.AUTO else BUDGETS[precision]
        acc = _try_exact(req, budget, token)
        exact = acc is not None
        if acc is None:
            acc = self._monte_carlo(req, budget, token, t0)
        res = EquityResult(acc.result(exact), exact, acc.count, time.perf_counter() - t0)
        with self._lock:
            self._cache[key] = res
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return res

    def _monte_carlo(
        self, req: EquityRequest, budget: Budget, token: CancelToken, t0: float
    ) -> _Acc:
        sampler = _Sampler(req)
        total = _Acc(len(req.ranges), req.pots)
        root = np.random.SeedSequence(req.seed)
        n_batches = max(1, math.ceil(budget.max_samples / BATCH))
        # Con semilla el resultado no puede depender del reloj ni del orden de los
        # hilos: número de lotes fijo y suma en orden.
        if req.seed is not None:
            seeds = root.spawn(n_batches)
            with ThreadPoolExecutor(self.threads) as ex:
                for part in ex.map(lambda s: sampler.batch(s, BATCH, token), seeds):
                    total.merge(part)
            return total
        with ThreadPoolExecutor(self.threads) as ex:
            todo = n_batches
            pending = set()
            stop = False
            while pending or (todo and not stop):
                while todo and not stop and len(pending) < self.threads:
                    pending.add(ex.submit(sampler.batch, root.spawn(1)[0], BATCH, token))
                    todo -= 1
                done, pending = wait(pending, return_when=FIRST_COMPLETED)
                for f in done:
                    total.merge(f.result())
                token.check()
                stop = (
                    total.max_se() <= budget.target_se
                    or time.perf_counter() - t0 >= budget.max_seconds
                )
        return total


def equity_vs_combos(
    hero: Sequence[int],
    weights: np.ndarray,
    board: Sequence[int],
    token: CancelToken | None = None,
    dead: Sequence[int] = (),
    max_boards: int = 1500,
    seed: int = 0,
) -> tuple[np.ndarray, np.ndarray]:
    """Equity de `hero` frente a CADA combinación rival. Devuelve (índices, equity).

    Exacta en flop, turn y river; en preflop usa `max_boards` mesas aleatorias
    comunes a todas las combinaciones.
    """
    token = token or CancelToken()
    used = [*hero, *board, *dead]
    check_unique(used)
    idx = np.nonzero(remove_cards(weights, used) > 0)[0]
    if not len(idx):
        raise CardError("El rango rival queda vacío")
    if board:
        bk, bm = _boards(board, used)
    else:
        rng = np.random.default_rng(seed)
        deck = np.array([c for c in range(52) if c not in set(used)])
        pick = deck[np.argsort(rng.random((max_boards, len(deck))), axis=1)[:, :5]]
        bk = CARD_KEYS[pick].sum(axis=1, dtype=np.uint32)
        bm = CARD_MASKS[pick].sum(axis=1, dtype=np.uint64)
    base = np.uint64(sum(int(CARD_MASKS[c]) for c in board))
    hk = np.uint32(sum(int(CARD_KEYS[c]) for c in hero))
    hm = np.uint64(sum(int(CARD_MASKS[c]) for c in hero))
    hr = rank7(hk + bk, hm | bm).astype(np.int32)
    num = np.zeros(len(idx))
    den = np.zeros(len(idx))
    step = 256
    for lo in range(0, len(bk), step):
        token.check()
        k, m = bk[lo : lo + step], bm[lo : lo + step]
        cm = COMBO_MASKS[idx][:, None]
        r = rank7(COMBO_KEYS[idx][:, None] + k[None, :], cm | m[None, :]).astype(np.int32)
        ok = (cm & (m ^ base)[None, :]) == 0
        h = hr[lo : lo + step][None, :]
        num += (((h > r) + 0.5 * (h == r)) * ok).sum(axis=1)
        den += ok.sum(axis=1)
    return idx, np.where(den > 0, num / np.maximum(den, 1), 0.5)
