"""Representación de cartas: entero 0..51 = rango * 4 + palo."""

from __future__ import annotations

from collections.abc import Iterable

RANKS = "23456789TJQKA"
SUITS = "cdhs"
SUIT_SYMBOLS = {"c": "♣", "d": "♦", "h": "♥", "s": "♠"}


class CardError(ValueError):
    """Carta ilegible o conjunto de cartas imposible."""


def parse_card(text: str) -> int:
    t = text.strip()
    for letter, symbol in SUIT_SYMBOLS.items():
        t = t.replace(symbol, letter)
    if t.startswith("10"):
        t = "T" + t[2:]
    if len(t) != 2 or t[0].upper() not in RANKS or t[1].lower() not in SUITS:
        raise CardError(f"Carta no válida: {text!r}")
    return RANKS.index(t[0].upper()) * 4 + SUITS.index(t[1].lower())


def parse_cards(text: str) -> list[int]:
    """Admite 'AhKd', 'Ah Kd', 'Ah,Kd' y '10h'."""
    t = text.replace(",", " ").replace("10", "T")
    for letter, symbol in SUIT_SYMBOLS.items():
        t = t.replace(symbol, letter)
    t = "".join(t.split())
    if len(t) % 2:
        raise CardError(f"Texto de cartas incompleto: {text!r}")
    cards = [parse_card(t[i : i + 2]) for i in range(0, len(t), 2)]
    check_unique(cards)
    return cards


def card_str(card: int) -> str:
    return RANKS[card >> 2] + SUITS[card & 3]


def cards_str(cards: Iterable[int]) -> str:
    return " ".join(card_str(c) for c in cards)


def pretty(card: int) -> str:
    s = card_str(card)
    return s[0].replace("T", "10") + SUIT_SYMBOLS[s[1]]


def check_unique(cards: Iterable[int]) -> None:
    seen: set[int] = set()
    for c in cards:
        if not 0 <= c < 52:
            raise CardError(f"Índice de carta fuera de rango: {c}")
        if c in seen:
            raise CardError(f"Carta duplicada: {card_str(c)}")
        seen.add(c)
