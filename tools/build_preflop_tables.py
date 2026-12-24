"""Genera src/kbpoker/data/preflop.npz (reproducible, ~2–4 min).

Contenido:
  equity    (169,169) equity all-in preflop de la clase i contra la clase j
  combos    (169,169) combinaciones de j compatibles con una mano concreta de i
  strength  (169,)    orden de fuerza: media de equity vs. cualquier mano y vs. top 30 %
  pf_stacks, pf_push, pf_call, pf_exploit
            equilibrio push/fold ciega pequeña contra ciega grande, sin rake ni ante,
            con la explotabilidad medida (en BB por mano) de cada solución
"""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "src"))

from kbpoker.stats.equity import equity_vs_combos  # noqa: E402
from kbpoker.stats.ranges import CLASS_COMBOS, COMBO_CLASS, COMBOS, N_COMBOS  # noqa: E402

BOARDS = 40_000


def row(i: int) -> tuple[np.ndarray, np.ndarray]:
    hero = COMBOS[np.nonzero(COMBO_CLASS == i)[0][0]].tolist()
    idx, eq = equity_vs_combos(hero, np.ones(N_COMBOS), [], max_boards=BOARDS, seed=1000 + i)
    cls = COMBO_CLASS[idx]
    n = np.bincount(cls, minlength=169)
    s = np.bincount(cls, weights=eq, minlength=169)
    return np.where(n > 0, s / np.maximum(n, 1), 0.5), n


def push_fold(eq: np.ndarray, combos: np.ndarray, stack: float, iters: int = 20_000):
    prior = CLASS_COMBOS / N_COMBOS
    cond = combos / combos.sum(axis=1, keepdims=True)  # P(j | i)
    showdown = stack * (2 * eq - 1)  # ganancia de i al ver las cartas
    push, call = np.ones(169), np.ones(169)

    def sb_gain(c):  # EV(push) - EV(fold)
        return (cond * (c * showdown + (1 - c) * 1.0)).sum(axis=1) + 0.5

    def bb_gain(p):  # EV(call) - EV(fold) ponderado por P(push)
        return (cond * p * (showdown + 1.0)).sum(axis=1)

    for t in range(1, iters + 1):
        step = 2 / (t + 2)
        push += step * ((sb_gain(call) > 0) - push)
        call += step * ((bb_gain(push) > 0) - call)
    gs, gb = sb_gain(call), bb_gain(push)
    exploit = (prior * (np.maximum(gs, 0) - push * gs)).sum()
    exploit += (prior * (np.maximum(gb, 0) - call * gb)).sum()
    return push, call, exploit


def main() -> None:
    t0 = time.time()
    with ThreadPoolExecutor(4) as ex:
        rows = list(ex.map(row, range(169)))
    eq = np.array([r[0] for r in rows])
    combos = np.array([r[1] for r in rows])
    eq = (eq + 1 - eq.T) / 2  # antisimetría: reduce el ruido a la mitad
    w = CLASS_COMBOS
    vs_any = (eq * combos).sum(1) / combos.sum(1)
    strength = vs_any
    for _ in range(10):
        order = np.argsort(-strength)
        cum = np.cumsum(w[order]) / N_COMBOS
        top = np.zeros(169)
        top[order[cum <= 0.30]] = 1
        vs_top = (eq * combos * top).sum(1) / (combos * top).sum(1)
        strength = (vs_any + vs_top) / 2
    stacks = np.concatenate([np.arange(1, 10, 0.5), np.arange(10, 21, 1.0)])
    sols = [push_fold(eq, combos, s) for s in stacks]
    for s, (p, c, e) in zip(stacks, sols, strict=True):
        print(f"{s:5.1f} BB push {np.dot(p, w) / N_COMBOS:6.1%} "
              f"call {np.dot(c, w) / N_COMBOS:6.1%} explotabilidad {e:.2e} BB")  # fmt: skip
    out = ROOT / "src/kbpoker/data/preflop.npz"
    np.savez_compressed(
        out, equity=eq.astype(np.float32), combos=combos.astype(np.uint8),
        strength=strength.astype(np.float32), pf_stacks=stacks.astype(np.float32),
        pf_push=np.array([s[0] for s in sols], np.float32),
        pf_call=np.array([s[1] for s in sols], np.float32),
        pf_exploit=np.array([s[2] for s in sols], np.float32),
    )  # fmt: skip
    print(out, out.stat().st_size, f"{time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
