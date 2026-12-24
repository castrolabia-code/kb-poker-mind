"""Genera src/kbpoker/data/glyphs.npz: plantillas de rangos, palos y botón de dealer.

Las tipografías (SIL OFL / Apache-2.0) se descargan de github.com/google/fonts. Solo se
guardan mapas de 32×32 de los símbolos necesarios, no las tipografías.
Uso: python tools/build_card_templates.py CARPETA_DE_FUENTES
"""

import sys
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "src"))

from kbpoker.vision.cards import normalize_glyph  # noqa: E402

BASE = "https://raw.githubusercontent.com/google/fonts/main/"
RANK_FONTS = [
    "ofl/lato/Lato-Bold.ttf", "ofl/lato/Lato-Regular.ttf", "ofl/anton/Anton-Regular.ttf",
    "ofl/bebasneue/BebasNeue-Regular.ttf", "ofl/poppins/Poppins-SemiBold.ttf",
    "ofl/ptsans/PT_Sans-Web-Bold.ttf", "ofl/rajdhani/Rajdhani-Bold.ttf",
    "ofl/barlowcondensed/BarlowCondensed-SemiBold.ttf", "ofl/ptserif/PT_Serif-Web-Bold.ttf",
    "ofl/lora/Lora[wght].ttf", "ofl/roboto/Roboto[wdth,wght].ttf",
    "ofl/oswald/Oswald[wght].ttf", "ofl/montserrat/Montserrat[wght].ttf",
    "ofl/opensans/OpenSans[wdth,wght].ttf", "ofl/robotocondensed/RobotoCondensed[wght].ttf",
    "ofl/playfairdisplay/PlayfairDisplay[wght].ttf", "ofl/sourcesans3/SourceSans3[wght].ttf",
    "ofl/arimo/Arimo[wght].ttf", "ofl/tinos/Tinos-Bold.ttf",
    # «J» con remate superior, como en Tahoma o Verdana
    "ofl/cousine/Cousine-Bold.ttf", "ofl/robotomono/RobotoMono[wght].ttf",
    "ofl/ptmono/PTM55FT.ttf", "ofl/ubuntusansmono/UbuntuSansMono[wght].ttf",
    "ofl/jetbrainsmono/JetBrainsMono[wght].ttf", "ofl/firacode/FiraCode[wght].ttf",
]  # fmt: skip
SUIT_FONTS = [
    "ofl/notosanssymbols2/NotoSansSymbols2-Regular.ttf",
    "ofl/notosanssymbols/NotoSansSymbols[wght].ttf",
    "ofl/notosansmath/NotoSansMath-Regular.ttf",
    "ofl/notoemoji/NotoEmoji[wght].ttf",
    "ofl/kosugimaru/KosugiMaru-Regular.ttf",
    "ofl/kosugi/Kosugi-Regular.ttf",
    "ofl/mplusrounded1c/MPLUSRounded1c-Bold.ttf",
    "ofl/nanumgothic/NanumGothic-Regular.ttf",
    "ofl/delagothicone/DelaGothicOne-Regular.ttf",
    "ofl/rocknrollone/RocknRollOne-Regular.ttf",
    "ofl/sawarabigothic/SawarabiGothic-Regular.ttf",
    "ofl/zenmarugothic/ZenMaruGothic-Bold.ttf",
    "ofl/potta-one/PottaOne-Regular.ttf",
    "ofl/reggaeone/ReggaeOne-Regular.ttf",
    "ofl/shipporimincho/ShipporiMincho-Regular.ttf",
    "ofl/arimo/Arimo[wght].ttf",
]
RANK_TEXT = {**{r: r for r in "23456789TJQKA"}, "10": "T"}


def fetch(rel: str, folder: Path) -> Path | None:
    p = folder / rel.rsplit("/", 1)[1].replace("[", "_").replace("]", "")
    if not p.exists():
        url = BASE + rel.replace("[", "%5B").replace("]", "%5D").replace(",", "%2C")
        try:
            p.write_bytes(urllib.request.urlopen(url, timeout=30).read())
        except OSError as exc:
            print("omitida", rel, exc)
            return None
    return p


def draw(text: str, font: ImageFont.FreeTypeFont) -> np.ndarray | None:
    im = Image.new("L", (400, 300), 0)
    ImageDraw.Draw(im).text((60, 40), text, font=font, fill=255)
    a = np.asarray(im)
    ys, xs = np.nonzero(a > 127)
    if not len(ys):
        return None
    return a[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]


def bezier_suits() -> dict[str, list[np.ndarray]]:
    """Palos dibujados: cubren estilos que las tipografías no traen."""
    out: dict[str, list[np.ndarray]] = {s: [] for s in "cdhs"}
    n = 240
    y, x = np.mgrid[0:n, 0:n] / n
    for k in (0.9, 1.0, 1.15):
        X, Y = (x - 0.5) * k, y
        diamond = np.abs(X) / 0.36 + np.abs(Y - 0.5) / 0.48 <= 1
        soft = (np.abs(X) / 0.40) ** 0.8 + (np.abs(Y - 0.5) / 0.48) ** 0.8 <= 1
        r = 0.235
        lobes = ((np.abs(X) - 0.215) ** 2 + (Y - 0.29) ** 2) <= r * r
        body = (Y >= 0.29) & (np.abs(X) <= 0.43 * (1 - ((Y - 0.29) / 0.66).clip(0, 1) ** 1.35))
        heart = lobes | (body & (Y <= 0.95))
        up = heart[::-1]
        up = np.vstack([up[int(n * 0.0) :]])
        small = np.zeros_like(up)
        m = int(n * 0.86)
        idx = (np.arange(m) / 0.86).astype(int).clip(0, n - 1)
        small[:m] = up[idx]
        stem = (Y >= 0.6) & (np.abs(X) <= 0.03 + 0.16 * ((Y - 0.6) / 0.4).clip(0, 1) ** 3)
        spade = small | stem
        rc = 0.21
        club = ((X**2 + (Y - 0.24) ** 2) <= rc**2) | (
            ((np.abs(X) - 0.235) ** 2 + (Y - 0.58) ** 2) <= rc**2
        ) | ((np.abs(X) < 0.09) & (Y > 0.3) & (Y < 0.7)) | (stem & (Y >= 0.5))  # fmt: skip
        for s, a in (("d", diamond), ("d", soft), ("h", heart), ("s", spade), ("c", club)):
            ys, xs = np.nonzero(a)
            out[s].append(
                (a[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1] * 255).astype(np.uint8)
            )
    return out


def main() -> None:
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    rank_imgs, rank_lab, suit_imgs, suit_lab = [], [], [], []
    for rel in RANK_FONTS:
        p = fetch(rel, folder)
        if not p:
            continue
        for weight in (400, 700, 900) if "wght" in rel else (None,):
            f = ImageFont.truetype(str(p), 120)
            if weight:
                axes = f.get_variation_axes()
                vals = []
                for a in axes:
                    name = a["name"].decode() if isinstance(a["name"], bytes) else a["name"]
                    is_w = "eight" in name
                    vals.append(min(weight, a["maximum"]) if is_w else a["default"])
                f.set_variation_by_axes(vals)
            for text, lab in RANK_TEXT.items():
                g = draw(text, f)
                if g is not None:
                    rank_imgs.append(normalize_glyph(g))
                    rank_lab.append(lab)
            rank_imgs.append(normalize_glyph(draw("D", f)))
            rank_lab.append("D")
    for rel in SUIT_FONTS:
        p = fetch(rel, folder)
        if not p:
            continue
        f = ImageFont.truetype(str(p), 160)
        notdef = draw("\uffff", f)
        for s, ch in zip("cdhs", "♣♦♥♠", strict=True):
            g = draw(ch, f)
            if g is None or (notdef is not None and np.array_equal(g, notdef)):
                continue
            suit_imgs.append(normalize_glyph(g))
            suit_lab.append(s)
    for s, gs in bezier_suits().items():
        for g in gs:
            suit_imgs.append(normalize_glyph(g))
            suit_lab.append(s)
    out = ROOT / "src/kbpoker/data/glyphs.npz"
    np.savez_compressed(
        out, rank_imgs=np.array(rank_imgs), rank_labels=np.array(rank_lab),
        suit_imgs=np.array(suit_imgs), suit_labels=np.array(suit_lab),
    )  # fmt: skip
    if len(sys.argv) > 2:  # hoja de contactos para revisión visual
        Image.fromarray(np.hstack(suit_imgs)).save(sys.argv[2])
    print(out, len(rank_imgs), len(suit_imgs), out.stat().st_size)


if __name__ == "__main__":
    main()
