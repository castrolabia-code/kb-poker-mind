"""Genera src/kbpoker/data/icon.ico (pica clara sobre fondo oscuro)."""

from pathlib import Path

from PIL import Image, ImageDraw

N = 1024
im = Image.new("RGBA", (N, N), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle((40, 40, N - 40, N - 40), 210, fill=(23, 29, 32, 255))
ink = (201, 194, 255, 255)
d.ellipse((232, 420, 532, 720), fill=ink)
d.ellipse((492, 420, 792, 720), fill=ink)
d.polygon([(512, 190), (262, 480), (512, 640), (762, 480)], fill=ink)
d.polygon([(512, 560), (610, 830), (414, 830)], fill=ink)
out = Path(__file__).parent.parent / "src/kbpoker/data/icon.ico"
im.save(out, sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
im.resize((256, 256), Image.LANCZOS).save(out.with_suffix(".png"))
