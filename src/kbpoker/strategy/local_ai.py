"""IA local OPCIONAL (llama.cpp aportado por el usuario). Solo redacta.

Recibe el texto ya calculado y lo reformula. Se ejecuta como proceso aparte, bajo
demanda, y al terminar libera toda su memoria. Si la respuesta contiene un número
o una acción que no estaban en los datos, se descarta y queda la plantilla.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from kbpoker.core.state import Action

TIMEOUT = 45


def _numbers(text: str) -> set[str]:
    return {n.replace(",", ".").rstrip("0").rstrip(".") if "." in n.replace(",", ".") else n
            for n in re.findall(r"\d+(?:[.,]\d+)?", text)}  # fmt: skip


def validate(answer: str, facts: str) -> str | None:
    """Texto aceptable o None. No se admite ninguna cifra ni acción nueva."""
    a = " ".join(answer.split())
    if not 15 <= len(a) <= 400 or not _numbers(a) <= _numbers(facts):
        return None
    for act in Action:
        word = re.compile(rf"\b{re.escape(act.value)}\b", re.I)
        if word.search(a) and not word.search(facts):
            return None
    return a


def explain(exe: str, model: str, facts: str) -> str | None:
    if not (Path(exe).is_file() and Path(model).is_file()):
        return None
    prompt = (
        "Reescribe en español claro, en una o dos frases, esta conclusión de un análisis de "
        "póker. No añadas cifras ni consejos nuevos.\n" + facts
    )
    cmd = [exe, "-m", model, "-st", "-n", "90", "-c", "1024", "--temp", "0.2",
           "--no-display-prompt", "--reasoning-budget", "0", "-p", prompt]  # fmt: skip
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        r = subprocess.run(
            cmd, capture_output=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL, creationflags=flags
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return validate(r.stdout.decode("utf-8", "replace"), facts)
