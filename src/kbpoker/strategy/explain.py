"""Explicaciones deterministas en español a partir de un `Analysis`."""

from __future__ import annotations

import re

from kbpoker.core.state import ACTION_ES, Action
from kbpoker.stats.metrics import format_amount

from .engine import Analysis, Basis


def pct(x: float, digits: int = 0) -> str:
    return f"{100 * x:.{digits}f} %"


def action_text(an: Analysis, unit: str = "bb", with_amount: bool = False) -> str:
    r = an.recommendation
    if r is None:
        return ""
    text = f"{r.action.value} — {ACTION_ES[r.action]}"
    if with_amount and r.to > 0 and r.action is not Action.FOLD:
        verb = " a " if r.action in (Action.RAISE, Action.ALL_IN) else " "
        text += verb + format_amount(r.to, unit, an.big_blind, an.currency)
    return text


def brief(an: Analysis, hero: int) -> str:
    """Una o dos frases; nunca introduce cifras que no estén en `an`."""
    r = an.recommendation
    if r is None:
        return an.warnings[0] if an.warnings else ""
    me = an.seats[hero]
    eq = pct(me.equity)
    need = pct(an.break_even)
    outs = ""
    if an.draws and an.draws.outs and an.hand_name in ("Carta alta", "Pareja"):
        outs = f" {len(an.draws.outs)} cartas mejoran tu mano."
    cat = (an.preflop_category or "").lower()
    texts = {
        "fold": f"Igualar exige {need} de equity y se estima {eq}.{outs}",
        "fold_price": f"La equity ({eq}) roza el {need} exigido, pero no se cobraría entera.{outs}",
        "call": f"La equity estimada ({eq}) supera el {need} que exige el bote.{outs}",
        "check": f"Con {eq} de equity, apostar no mejora el resultado esperado.{outs}",
        "value": f"Por valor: {eq} de equity frente a los rangos supuestos.",
        "semibluff": f"Semifarol: {eq} de equity más la opción de que se retiren.{outs}",
        "bluff": f"Farol: solo {eq} de equity; depende de que se retiren.",
        "open_call": f"No es mano para subir, pero completar exige {need} y se estima {eq}.",
        "open_yes": f"{cat.capitalize()} dentro del rango de apertura desde {an.position}.",
        "open_no": f"{cat.capitalize()} fuera del rango de apertura desde {an.position}.",
        "open_check": f"{cat.capitalize()}: ver el flop gratis.",
        "pushfold_push": "Ciega contra ciega con stack corto: "
        + ("all-in" if r.action is not Action.FOLD else "retirarse")
        + " es la jugada de equilibrio del juego all-in o fold.",
        "pushfold_call": "Frente al all-in de la ciega pequeña: "
        + ("pagar" if r.action is not Action.FOLD else "retirarse")
        + " es la jugada de equilibrio del juego all-in o fold.",
    }
    reason = r.reason
    if reason == "fold" and me.equity >= an.break_even:
        reason = "fold_price"
    return texts[reason].strip()


LIMITS = {
    Basis.VERIFIED: "Equilibrio del juego reducido a all-in o fold; no del juego completo.",
    Basis.APPROX: "EV estimado con rangos supuestos; no es una solución GTO.",
    Basis.HEURISTIC: "Regla orientativa por posición; no es una solución GTO.",
}


def advanced(an: Analysis, hero: int, unit: str = "bb") -> list[str]:
    """Líneas del modo avanzado."""
    r = an.recommendation
    if r is None:
        return list(an.warnings)
    amt = lambda v: format_amount(v, unit, an.big_blind, an.currency)  # noqa: E731
    me = an.seats[hero]
    out = [f"{r.basis.value} · confianza {r.confidence}"]
    margin = "exacto" if an.equity.exact else f"±{100 * an.equity.players[0].margin95:.1f}"
    line = (
        f"Ganar {pct(me.win, 1)} · Empatar {pct(me.tie, 1)} · Equity {pct(me.equity, 1)} ({margin})"
    )
    out.append(line)
    if an.to_call > 0:
        out.append(f"Pagar {amt(an.to_call)} · pot odds {pct(an.pot_odds, 1)}")
    if an.pot is not None and an.spr is not None:
        out.append(f"Bote {amt(an.pot)} · efectivo {amt(an.effective)} · SPR {an.spr:.1f}")
    if r.options:
        evs = " · ".join(
            f"{o.action.value}{' ' + amt(o.to) if o.to else ''} {o.ev / an.big_blind:+.1f}"
            for o in r.options
        )
        out.append(f"EV en BB: {evs}")
    out += r.assumptions
    out.append(LIMITS[r.basis])
    return [re.sub(r"(?<=\d)%", " %", t) for t in out]
