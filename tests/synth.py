"""Mesas y cartas sintéticas para validar la visión.

Usa tipografías del sistema que NO intervienen en las plantillas de la aplicación.
No imita ninguna sala concreta: mide si el reconocimiento generaliza.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from kbpoker.core.cards import SUIT_SYMBOLS, card_str

_WIN = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
_CANDIDATES = [
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
    "/usr/share/fonts/truetype/crosextra/Carlito-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    str(_WIN / "arialbd.ttf"), str(_WIN / "segoeuib.ttf"),
    str(_WIN / "verdanab.ttf"), str(_WIN / "tahomabd.ttf"), str(_WIN / "calibrib.ttf"),
]  # fmt: skip
_SUIT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    str(_WIN / "seguisym.ttf"), str(_WIN / "arial.ttf"),
]  # fmt: skip
FONTS = [p for p in _CANDIDATES if Path(p).exists()]
SUIT_FONTS = [p for p in _SUIT_CANDIDATES if Path(p).exists()]

FOUR = {"s": (25, 25, 28), "h": (200, 25, 35), "c": (20, 130, 50), "d": (25, 80, 190)}
TWO = {"s": (20, 20, 20), "c": (20, 20, 20), "h": (205, 20, 30), "d": (205, 20, 30)}


@functools.lru_cache(maxsize=256)
def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def draw_card(card: int, w: int, h: int, style: str = "white", f: int = 0, sf: int = 0,
              ten: str = "10", below: bool = True) -> Image.Image:  # fmt: skip
    """style: 'white' (4 colores), 'white2' (2 colores) o 'solid' (fondo de color)."""
    k = 4
    W, Hh = w * k, h * k
    rank, suit = card_str(card)
    rank = ten if rank == "T" else rank
    pal = TWO if style == "white2" else FOUR
    face, ink = (pal[suit], (255, 255, 255)) if style == "solid" else ((250, 250, 250), pal[suit])
    if style == "solid" and suit == "s":
        face = (60, 62, 70)
    im = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, W - 1, Hh - 1), radius=W // 12, fill=face)
    rf = font(FONTS[f % len(FONTS)], int(Hh * 0.40))
    box = d.textbbox((0, 0), rank, font=rf)
    d.text((W * 0.09 - box[0], Hh * 0.07 - box[1]), rank, font=rf, fill=ink)
    s_f = font(SUIT_FONTS[sf % len(SUIT_FONTS)], int(Hh * 0.46))
    sym = SUIT_SYMBOLS[suit]
    sb = d.textbbox((0, 0), sym, font=s_f)
    x = W * 0.10 if below else W * 0.5
    d.text((x - sb[0], Hh * 0.55 - sb[1]), sym, font=s_f, fill=ink)
    return im.resize((w, h), Image.LANCZOS)


def on_felt(im: Image.Image, pad: int = 0, felt=(24, 78, 60)) -> np.ndarray:
    base = Image.new("RGB", (im.width + 2 * pad, im.height + 2 * pad), felt)
    base.paste(im, (pad, pad), im)
    return np.asarray(base)[:, :, ::-1].copy()


def degrade(bgr: np.ndarray, rng: np.random.Generator, blur: float, noise: float) -> np.ndarray:
    im = Image.fromarray(bgr[:, :, ::-1]).filter(ImageFilter.GaussianBlur(blur))
    a = np.asarray(im).astype(float) + rng.normal(0, noise, (*bgr.shape[:2], 3))
    return a.clip(0, 255).astype(np.uint8)[:, :, ::-1].copy()


def draw_table(spec: dict, layout: dict, size=(1160, 800), style="white", f=0, felt=(24, 78, 60)):
    """spec: board, pot, button, seats={i: dict(cards|'back'|None, stack, bet)}. BGR."""
    W, H = size
    im = Image.new("RGB", size, felt)
    d = ImageDraw.Draw(im)

    def px(name):
        x, y, w, h = layout[name]
        return round(x * W), round(y * H), round(w * W), round(h * H)

    def text(name, s, color=(240, 240, 240), plate=None):
        x, y, w, h = px(name)
        if plate:
            d.rounded_rectangle((x, y, x + w, y + h), 5, fill=plate)
        ft = font(FONTS[f % len(FONTS)], max(8, round(h * 0.62)))
        b = d.textbbox((0, 0), s, font=ft)
        d.text((x + (w - b[2] + b[0]) / 2 - b[0], y + (h - b[3] + b[1]) / 2 - b[1]), s,
               font=ft, fill=color)  # fmt: skip

    for i, c in enumerate(spec.get("board", [])):
        x, y, w, h = px(f"board{i}")
        card = draw_card(c, w, h, style, f, f)
        im.paste(card, (x, y), card)
    if spec.get("pot"):
        text("pot", spec["pot"])
    for i, s in spec["seats"].items():
        for j in (0, 1):
            x, y, w, h = px(f"seat{i}.card{j}")
            if s.get("cards") == "back":
                d.rounded_rectangle((x, y, x + w, y + h), 5, fill=(150, 30, 40))
                for t in range(6, w - 4, 8):
                    d.line((x + t, y + 4, x + t, y + h - 4), fill=(190, 80, 80), width=2)
            elif s.get("cards"):
                card = draw_card(s["cards"][j], w, h, style, f, f)
                im.paste(card, (x, y), card)
        if s.get("stack"):
            text(f"seat{i}.stack", s["stack"], (235, 215, 130), (20, 22, 26))
        if s.get("bet"):
            text(f"seat{i}.bet", s["bet"])
    if spec.get("button") is not None:
        x, y, w, h = px(f"seat{spec['button']}.button")
        r = round(min(w, h) * 0.40)
        cx, cy = x + w // 2, y + h // 2
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(245, 240, 225))
        ft = font(FONTS[f % len(FONTS)], round(r * 1.3))
        b = d.textbbox((0, 0), "D", font=ft)
        d.text((cx - (b[0] + b[2]) / 2, cy - (b[1] + b[3]) / 2), "D", font=ft, fill=(30, 30, 30))
    return np.asarray(im)[:, :, ::-1].copy()
