"""Correspondencia entre asientos y puestos en pantalla."""

from kbpoker.core.state import TableState


def slot_of(state: TableState, seat: int) -> int:
    """El usuario ocupa siempre el puesto 0 (abajo); el resto, en sentido horario."""
    base = state.hero if state.hero is not None else state.players[0].seat
    return (seat - base) % state.n_seats


def fit(
    content_w: float, content_h: float, w: float, h: float
) -> tuple[float, float, float, float]:
    """Rectángulo centrado de mayor tamaño que conserva la proporción."""
    k = min(w / content_w, h / content_h)
    return (w - content_w * k) / 2, (h - content_h * k) / 2, content_w * k, content_h * k
