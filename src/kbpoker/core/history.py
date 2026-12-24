"""Importación de historiales de manos finalizadas (texto exportado por GGPoker).

Es la vía de entrada más fiable: no hay visión artificial de por medio. Cada mano
se convierte en una lista de instantáneas (`TableState`), una por decisión. Nada
se guarda en disco. Las manos sin sección de resumen se rechazan: solo se admiten
manos terminadas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .cards import parse_cards
from .state import EPS, Action, Player, StateError, TableState

MAX_FILE_BYTES = 32 * 1024 * 1024


class HistoryError(ValueError):
    pass


@dataclass
class ReplayedHand:
    hand_id: str
    title: str
    steps: list[TableState] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


_NUM = r"[^\d\s\[\]():]{0,3}([\d,]*\.?\d+)"
_HEAD = re.compile(
    r"Hand #(?P<id>\w+):\s*(?P<game>.+?)\s*\((?P<cur>[^\d\s(]{0,3})(?P<sb>[\d,.]+)/"
    r"[^\d\s]{0,3}(?P<bb>[\d,.]+)[^)]*\)"
)
_TABLE = re.compile(r"Table '(?P<name>.*?)' (?P<max>\d+)-max Seat #(?P<btn>\d+) is the button")
_SEAT = re.compile(rf"^Seat (\d+): (.+?) \({_NUM} in chips\)")
_ACT = re.compile(
    r"^(?P<who>.+?): (?P<verb>folds|checks|calls|bets|raises|posts|shows|mucks|straddle)\b(?P<rest>.*)$"
)
_STREET = re.compile(r"^\*\*\* (?:FIRST )?(FLOP|TURN|RIVER) \*\*\*(.*)$")
_LATER_RUN = re.compile(r"^\*\*\* (?:SECOND|THIRD) (?:FLOP|TURN|RIVER|SHOWDOWN) \*\*\*")


def _num(text: str) -> float:
    return float(text.replace(",", ""))


def _amounts(text: str) -> list[float]:
    return [_num(x) for x in re.findall(r"\d[\d,]*(?:\.\d+)?|\.\d+", text)]


def split_hands(text: str) -> list[str]:
    parts = re.split(r"(?m)^(?=.*Hand #\w+:)", text.replace("\r\n", "\n").lstrip("\ufeff"))
    return [p.strip() for p in parts if "Hand #" in p]


def parse_file(path: str | Path) -> tuple[list[ReplayedHand], list[str]]:
    p = Path(path)
    if p.stat().st_size > MAX_FILE_BYTES:
        raise HistoryError("El archivo supera 32 MB.")
    return parse_text(p.read_text(encoding="utf-8", errors="replace"))


def parse_text(text: str) -> tuple[list[ReplayedHand], list[str]]:
    """Devuelve las manos legibles y la lista de errores de las descartadas."""
    hands, errors = [], []
    for chunk in split_hands(text):
        try:
            hands.append(parse_hand(chunk))
        except (HistoryError, StateError, ValueError) as exc:
            errors.append(f"{chunk.splitlines()[0][:60]}… → {exc}")
    if not hands and not errors:
        errors.append("No se encontró ninguna mano con formato reconocido.")
    return hands, errors


def parse_hand(text: str) -> ReplayedHand:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    head = _HEAD.search(lines[0])
    if not head:
        raise HistoryError("Cabecera no reconocida (solo cash games).")
    game = head["game"].lower()
    if "hold'em" not in game or "no limit" not in game:
        raise HistoryError("Solo se admite Texas Hold'em No Limit.")
    if "tournament" in lines[0].lower():
        raise HistoryError("Los torneos no están admitidos.")
    if not any(ln.startswith("*** SUMMARY") for ln in lines):
        raise HistoryError("La mano no está terminada (falta el resumen).")
    table = next((m for ln in lines[:4] if (m := _TABLE.search(ln))), None)
    if not table:
        raise HistoryError("Falta la línea de mesa.")
    n_seats = int(table["max"])

    players: list[Player] = []
    for ln in lines:
        if ln.startswith("*** "):
            break
        if m := _SEAT.match(ln):
            players.append(Player(int(m[1]), m[2], _num(m[3])))
    if len(players) < 2:
        raise HistoryError("Menos de dos jugadores.")
    n_seats = max(n_seats, max(p.seat for p in players))
    taken = {p.seat for p in players}
    players += [Player(s, empty=True) for s in range(1, n_seats + 1) if s not in taken]
    players.sort(key=lambda p: p.seat)
    by_name = {p.name: p.seat for p in players if not p.empty}

    bb = _num(head["bb"])
    st = TableState(
        n_seats=n_seats, players=players, button=int(table["btn"]), small_blind=_num(head["sb"]),
        big_blind=bb, min_raise=bb, currency=head["cur"],
    )  # fmt: skip
    hand = ReplayedHand(head["id"], f"#{head['id']} · {head['cur']}{head['sb']}/{head['bb']}")

    shown: dict[int, tuple[int, int]] = {}

    def snap(label: str, to_act: int | None = None, finished: bool = False) -> None:
        s = st.clone()
        s.label, s.to_act, s.finished = label, to_act, finished
        hand.steps.append(s)

    for ln in lines[1:]:
        if ln.startswith("*** SUMMARY"):
            break
        if _LATER_RUN.match(ln):
            hand.notes.append("Se repartió varias veces: solo se analiza el primer reparto.")
            break
        if ln.startswith("Dealt to "):
            m = re.match(r"Dealt to (.+?) \[(.+?)\]", ln)
            if m and m[1] in by_name:
                cards = parse_cards(m[2])
                if len(cards) != 2:
                    raise HistoryError("Número de cartas propias incorrecto.")
                st.hero = by_name[m[1]]
                st.player(st.hero).cards = (cards[0], cards[1])
            continue
        if m := _STREET.match(ln):
            groups = re.findall(r"\[(.+?)\]", m[2])
            if not groups:
                raise HistoryError("Calle sin cartas.")
            new = [c for c in parse_cards(" ".join(groups)) if c not in st.board]
            st.next_street(new)
            snap(m[1].capitalize())
            continue
        if ln.startswith("Uncalled bet"):
            m = re.search(rf"\({_NUM}\) returned to (.+)$", ln)
            if m and m[2] in by_name:
                p = st.player(by_name[m[2]])
                back = min(_num(m[1]), p.bet)
                p.bet -= back
                p.committed -= back
                p.stack = (p.stack or 0.0) + back
            continue
        m = _ACT.match(ln)
        if not m or m["who"] not in by_name:
            continue
        seat, verb, rest = by_name[m["who"]], m["verb"], m["rest"]
        p = st.player(seat)
        nums = _amounts(rest)
        if verb in ("posts", "straddle"):
            if not nums:
                continue
            low = rest.lower()
            dead = "ante" in low or "missed" in low or "dead" in low
            st.post_blind(seat, nums[-1], live=not dead)
            if "straddle" in low or verb == "straddle":
                hand.notes.append("Mano con straddle: los rangos preflop son menos fiables.")
            continue
        if verb in ("shows", "mucks"):
            g = re.search(r"\[(.+?)\]", rest)
            if g and len(cards := parse_cards(g[1])) == 2:
                shown[seat] = (cards[0], cards[1])
            continue
        snap(f"Decisión de {p.name}", to_act=seat)
        if verb == "folds":
            st.apply(seat, Action.FOLD)
        elif verb == "checks":
            st.apply(seat, Action.CHECK)
        elif verb == "calls":
            # Un call all-in por menos es válido: se usa el importe real.
            amount = nums[0] if nums else st.to_call(seat)
            st.apply(seat, Action.CALL if p.bet + amount >= st.current_bet - EPS
                     else Action.ALL_IN, p.bet + amount)  # fmt: skip
        elif verb == "bets":
            st.apply(seat, Action.BET, p.bet + nums[0])
        elif verb == "raises":
            st.apply(seat, Action.RAISE, nums[-1])

    if st.hero is None:
        raise HistoryError("La mano no incluye las cartas del usuario.")
    for seat, cards in shown.items():
        p = st.player(seat)
        p.cards = cards
        p.revealed = True
    if any(p.bet > 0 for p in st.players):
        board = st.board
        st.next_street([])
        st.board = board
    snap("Final de la mano", finished=True)
    if not any(s.to_act == st.hero for s in hand.steps):
        hand.notes.append("El usuario no tomó ninguna decisión en esta mano.")
    return hand
