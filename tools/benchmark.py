"""Mide velocidad, CPU y memoria reales del motor en este equipo."""

import argparse
import json
import platform
import sys
import time
from pathlib import Path

import numpy as np
import psutil

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from kbpoker.core.cards import parse_cards  # noqa: E402
from kbpoker.stats.equity import EquityEngine, EquityRequest, Precision  # noqa: E402
from kbpoker.stats.ranges import N_COMBOS, parse_range, single  # noqa: E402

ANY = np.ones(N_COMBOS)
R20 = "20%"
CASES = [
    ("2 jug. preflop vs 20 %", "Ah Kd", [R20], ""),
    ("6 jug. preflop, todos aleatorios", "Ah Kd", [None] * 5, ""),
    ("9 jug. preflop, todos aleatorios", "Ah Kd", [None] * 8, ""),
    ("4 jug. preflop, rangos 20 %", "Ah Kd", [R20] * 3, ""),
    ("2 jug. flop vs 20 %", "Ah Kd", [R20], "As 7c 2d"),
    ("3 jug. flop vs 20 %", "Ah Kd", [R20] * 2, "As 7c 2d"),
    ("2 jug. river vs aleatorio", "Ah Kd", [None], "As 7c 2d Td 3h"),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    args = ap.parse_args()
    proc = psutil.Process()
    print(platform.platform(), "·", psutil.cpu_count(), "CPU ·",
          f"{psutil.virtual_memory().total / 2**30:.1f} GB RAM")  # fmt: skip
    rows = []
    for prec in Precision:
        for name, hero, vs, board in CASES:
            eng = EquityEngine()
            rs = [single(parse_cards(hero))] + [parse_range(v) if v else ANY for v in vs]
            req = EquityRequest(rs, parse_cards(board))
            cpu0 = time.process_time()
            t0 = time.perf_counter()
            r = eng.compute(req, prec)
            wall = time.perf_counter() - t0
            cpu = time.process_time() - cpu0
            p = r.players[0]
            rows.append({
                "modo": prec.value, "caso": name, "ms": round(wall * 1000), "cpu_ms": round(cpu * 1000),
                "exacto": r.exact, "muestras": r.samples, "equity": round(p.equity, 4),
                "ic95": round(p.margin95, 4), "rss_mb": round(proc.memory_info().rss / 2**20),
            })  # fmt: skip
            x = rows[-1]
            print(f"{x['modo']:<12}{name:<34}{x['ms']:>6} ms {x['cpu_ms']:>6} cpu-ms  "
                  f"{'exacto' if r.exact else 'MC':<7}{r.samples:>10}  eq {p.equity:.4f} ±{p.margin95:.4f}"
                  f"  RSS {x['rss_mb']} MB")  # fmt: skip
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
