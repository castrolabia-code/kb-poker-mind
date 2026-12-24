"""Editor de escenario: sirve para crear uno nuevo y para corregir datos leídos."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from kbpoker.core.cards import CardError, cards_str, parse_cards
from kbpoker.core.state import Player, StateError, TableState
from kbpoker.stats.ranges import RangeError, parse_range

STATES = ("Activo", "Retirado", "All-in", "Vacío")


def blank_state(n: int = 6) -> TableState:
    players = [Player(i, f"J{i}", 100.0) for i in range(1, n + 1)]
    s = TableState(n, players, button=1, small_blind=0.5, big_blind=1.0, hero=1, to_act=1)
    order = s.dealt_seats()
    s.player(order[0]).bet = s.player(order[0]).committed = 0.5
    s.player(order[1]).bet = s.player(order[1]).committed = 1.0
    s.player(order[0]).stack, s.player(order[1]).stack = 99.5, 99.0
    s.hero = s.to_act = 1
    return s


def _num(text: str, what: str) -> float | None:
    t = text.strip().replace(",", ".")
    if not t:
        return None
    try:
        v = float(t)
    except ValueError:
        raise StateError(f"{what}: «{text}» no es un número.") from None
    if not 0 <= v < 1e12:
        raise StateError(f"{what}: el importe debe ser positivo.")
    return v


def _fmt(v: float | None) -> str:
    return "" if v is None else f"{v:.2f}".rstrip("0").rstrip(".")


class Editor(QDialog):
    def __init__(self, state: TableState, parent: QWidget | None = None, notes: list[str] = ()):
        super().__init__(parent)
        self.setWindowTitle("Datos del escenario")
        self.base = state
        self.result_state: TableState | None = None
        self.only_ranges = False

        self.seats = QComboBox()
        self.seats.addItems([f"{n} jugadores" for n in (6, 7, 8, 9)])
        self.button, self.hero = QComboBox(), QComboBox()
        self.sb, self.bb, self.pot, self.board = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        self.board.setPlaceholderText("As 7c 2d — vacío en preflop")
        self.pot.setPlaceholderText("Total, con las apuestas en curso")

        left, right = QFormLayout(), QFormLayout()
        left.addRow("Mesa", self.seats)
        left.addRow("Dealer", self.button)
        left.addRow("Usuario", self.hero)
        right.addRow("Ciegas", self._pair(self.sb, self.bb))
        right.addRow("Bote", self.pot)
        right.addRow("Cartas comunitarias", self.board)
        top = QHBoxLayout()
        top.addLayout(left, 1)
        top.addLayout(right, 2)

        grid = QGridLayout()
        grid.setVerticalSpacing(5)
        heads = ("", "Estado", "Fichas", "Apuesta", "Cartas", "Rango supuesto (opcional)")
        for c, h in enumerate(heads):
            lb = QLabel(h)
            lb.setObjectName("hint")
            grid.addWidget(lb, 0, c)
        self.rows = []
        for i in range(9):
            tag, st = QLabel(str(i + 1)), QComboBox()
            st.addItems(STATES)
            stack, bet, cards, rng = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
            cards.setPlaceholderText("ocultas")
            rng.setPlaceholderText("automático · p. ej. 22+, ATs+, KQo o 15%")
            for w, width in ((stack, 80), (bet, 80), (cards, 80)):
                w.setMaximumWidth(width)
            for c, w in enumerate((tag, st, stack, bet, cards, rng)):
                grid.addWidget(w, i + 1, c)
                if isinstance(w, QWidget) and c:
                    w.setAccessibleName(f"{heads[c]} del asiento {i + 1}")
            self.rows.append((tag, st, stack, bet, cards, rng))
        grid.setColumnStretch(5, 1)

        hint = QLabel(
            "Cartas: valor y palo (s ♠, h ♥, d ♦, c ♣), por ejemplo «Ah Kd» o «10s 9s». "
            "Deja en blanco lo que no se sepa."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.error = QLabel("\n".join(notes))
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        self.error.setVisible(bool(notes))
        box = QDialogButtonBox()
        ok = box.addButton("Analizar", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setDefault(True)
        box.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)

        v = QVBoxLayout(self)
        v.setSpacing(12)
        v.addWidget(self.error)
        v.addLayout(top)
        v.addLayout(grid)
        v.addWidget(hint)
        v.addWidget(box)
        self.seats.currentIndexChanged.connect(self._resize_table)
        self._load(state)
        self.resize(760, self.sizeHint().height())

    @staticmethod
    def _pair(a: QWidget, b: QWidget) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(a)
        h.addWidget(QLabel("/"))
        h.addWidget(b)
        return w

    def _resize_table(self) -> None:
        n = self.seats.currentIndex() + 6
        for combo in (self.button, self.hero):
            cur = combo.currentIndex()
            combo.clear()
            combo.addItems([f"Asiento {i + 1}" for i in range(n)])
            combo.setCurrentIndex(min(max(cur, 0), n - 1))
        for i, row in enumerate(self.rows):
            for w in row:
                w.setVisible(i < n)

    def _load(self, s: TableState) -> None:
        n = max(6, s.n_seats)
        self.seats.setCurrentIndex(n - 6)
        self._resize_table()
        self.button.setCurrentIndex(s.button - 1)
        self.hero.setCurrentIndex((s.hero or 1) - 1)
        self.sb.setText(_fmt(s.small_blind) if s.bb_known else "")
        self.bb.setText(_fmt(s.big_blind) if s.bb_known else "")
        self.pot.setText(_fmt(s.pot))
        self.board.setText(cards_str(s.board))
        by_seat = {p.seat: p for p in s.players}
        for i, (_, st, stack, bet, cards, rng) in enumerate(self.rows):
            p = by_seat.get(i + 1)
            if p is None or p.empty:
                st.setCurrentText("Vacío")
                continue
            st.setCurrentText("Retirado" if p.folded else "All-in" if p.all_in else "Activo")
            stack.setText(_fmt(p.stack))
            bet.setText(_fmt(p.bet) if p.bet else "")
            if p.cards and (p.seat == s.hero or p.revealed):
                cards.setText(cards_str(p.cards))
            rng.setText(s.range_overrides.get(p.seat, ""))

    def build(self) -> TableState:
        n = self.seats.currentIndex() + 6
        hero = self.hero.currentIndex() + 1
        bb = _num(self.bb.text(), "Ciega grande")
        sb = _num(self.sb.text(), "Ciega pequeña")
        if bb is not None and bb <= 0:
            raise StateError("La ciega grande debe ser mayor que cero.")
        players, ranges = [], {}
        for i in range(n):
            _, st, stack, bet, cards, rng = self.rows[i]
            seat, kind = i + 1, st.currentText()
            old = next((p for p in self.base.players if p.seat == seat), None)
            p = Player(seat, old.name if old and old.name else f"J{seat}")
            p.empty, p.folded = kind == "Vacío", kind == "Retirado"
            if not p.empty:
                p.stack = (
                    0.0 if kind == "All-in" else _num(stack.text(), f"Fichas del asiento {seat}")
                )
                p.bet = _num(bet.text(), f"Apuesta del asiento {seat}") or 0.0
                p.committed = max(p.bet, old.committed if old else 0.0)
                if cards.text().strip():
                    c = parse_cards(cards.text())
                    if len(c) != 2:
                        raise CardError(f"El asiento {seat} debe tener dos cartas.")
                    p.cards = (c[0], c[1])
                    p.revealed = seat != hero
                if rng.text().strip():
                    parse_range(rng.text())
                    ranges[seat] = rng.text().strip()
            players.append(p)
        pot = _num(self.pot.text(), "Bote")
        bets = sum(p.bet for p in players)
        if pot is not None and pot < bets - 0.01:
            raise StateError(f"El bote ({_fmt(pot)}) es menor que las apuestas ({_fmt(bets)}).")
        board = parse_cards(self.board.text())
        top = max(p.bet for p in players)
        s = TableState(
            n, players, self.button.currentIndex() + 1,
            small_blind=sb if sb is not None else (bb or 1) / 2, big_blind=bb or 1.0,
            hero=hero, to_act=hero, collected=None if pot is None else max(0.0, pot - bets),
            min_raise=max(bb or 1.0, top), currency=self.base.currency, range_overrides=ranges,
            bb_known=bb is not None,
        )  # fmt: skip
        s.board = board
        if not s.player(hero).in_hand:
            s.to_act = None
        problems = s.problems()
        if s.player(s.button).empty:
            problems.append("El asiento del dealer está vacío.")
        if problems:
            raise StateError("\n".join(problems))
        return s

    def _same_facts(self, s: TableState) -> bool:
        """¿Solo han cambiado los rangos? Entonces se conserva el historial de acciones."""
        b = self.base
        if not b.history or s.n_seats != b.n_seats or b.finished:
            return False
        near = lambda x, y: (x is None) == (y is None) and abs((x or 0) - (y or 0)) < 0.006  # noqa: E731
        if (s.board, s.button, s.hero) != (b.board, b.button, b.hero) or not near(s.pot, b.pot):
            return False
        for p in s.players:
            q = b.player(p.seat)
            shown = q.cards if q.seat == b.hero or q.revealed else None
            if (p.empty, p.folded, p.cards) != (q.empty, q.folded, shown):
                return False
            if not p.empty and not (near(p.stack, q.stack) and near(p.bet, q.bet)):
                return False
        return True

    def _accept(self) -> None:
        try:
            s = self.build()
        except (CardError, StateError, RangeError) as exc:
            self.error.setText(str(exc))
            self.error.setVisible(True)
            return
        if self._same_facts(s):
            self.only_ranges = True
            ranges = s.range_overrides
            s = self.base.clone()
            s.range_overrides = ranges
        self.result_state = s
        self.accept()
