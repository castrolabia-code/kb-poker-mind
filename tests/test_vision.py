import cv2
import numpy as np
import pytest

from kbpoker.core.cards import card_str, parse_cards
from kbpoker.vision import layout as lay
from kbpoker.vision.cards import GlyphClassifier, read_card
from kbpoker.vision.ocr import Ocr, parse_amount
from kbpoker.vision.recognizer import Recognizer, auto_calibrate
from kbpoker.vision.video import MediaError, MediaSource, next_change
from tests import synth as S

pytestmark = pytest.mark.skipif(
    not S.FONTS or not S.SUIT_FONTS, reason="sin tipografías de prueba en este sistema"
)
P = parse_cards


@pytest.fixture(scope="module")
def rec():
    r = Recognizer()
    yield r
    r.release()


@pytest.mark.parametrize("style", ["white", "white2", "solid"])
@pytest.mark.parametrize("height", [44, 70, 120])
def test_card_reading(rec, style, height):
    """Tipografías no vistas: ninguna lectura errónea y pocas ilegibles."""
    rng = np.random.default_rng(height)
    unread = []
    for f in range(min(4, len(S.FONTS))):
        for c in range(52):
            im = S.draw_card(c, round(height * 0.7), height, style, f, f, below=bool(f % 2))
            a = S.degrade(S.on_felt(im), rng, rng.uniform(0, 0.6), 4)
            r = read_card(a, rec.clf)
            assert r.card in (c, None), f"{card_str(c)} leída como {card_str(r.card)}"
            if r.card is None:
                names = (S.FONTS[f], S.SUIT_FONTS[f % len(S.SUIT_FONTS)])
                fonts = "/".join(p.replace("\\", "/").rsplit("/", 1)[1] for p in names)
                unread.append(
                    f"{fonts} {card_str(c)}→{r.rank}{r.suit} {r.rank_conf:.2f} {r.suit_conf:.2f}"
                )
    assert len(unread) <= 0.05 * 52 * 4, "\n".join(unread)


def test_unreadable_is_not_invented(rec):
    rng = np.random.default_rng(0)
    noise = rng.integers(0, 255, (100, 70, 3)).astype(np.uint8)
    assert read_card(noise, rec.clf).card is None
    assert read_card(np.full((100, 70, 3), 250, np.uint8), rec.clf).card is None
    assert read_card(np.zeros((4, 4, 3), np.uint8), rec.clf).card is None
    im = S.on_felt(S.draw_card(P("Ah")[0], 70, 98))
    im[:60] = 30  # rango tapado
    assert read_card(im, rec.clf).card is None


@pytest.mark.parametrize(
    "text,value,bb",
    [
        ("$1,234.50", 1234.5, False), ("12.5 BB", 12.5, True), ("Pot: $3.20", 3.2, False),
        ("1.5K", 1500, False), ("€0,25", 0.25, False), ("1.234,50", 1234.5, False),
        ("$ 100", 100, False), ("7", 7, False), ("12 .5 BB", 12.5, True),
    ],
)  # fmt: skip
def test_parse_amount(text, value, bb):
    a = parse_amount(text)
    assert a.value == pytest.approx(value) and a.in_bb is bb


@pytest.mark.parametrize("text", ["", "abc", "$l2.5", "12.5.3.1", "5 10", "S50", "1,23,4", "$12O"])
def test_bad_ocr_is_unknown(text):
    assert parse_amount(text).value is None


def test_all_in_text():
    assert parse_amount("All-in").all_in and parse_amount("ALL IN").value == 0


def _spec(bb=True):
    u = " BB" if bb else ""
    d = "" if bb else "$"
    return {
        "board": P("As 7c 2d Td"), "pot": f"{d}37.5{u}", "button": 2,
        "seats": {
            0: dict(cards=P("Ah Kd"), stack=f"{d}81.6{u}"),
            1: dict(cards=None, stack=f"{d}100{u}"),
            2: dict(cards="back", stack=f"{d}56.5{u}", bet=f"{d}25{u}"),
            3: dict(cards=None, stack=f"{d}92.3{u}"),
            5: dict(cards="back", stack=f"{d}140{u}"),
        },
    }  # fmt: skip


@pytest.mark.parametrize("n", [6, 7, 8, 9])
@pytest.mark.parametrize("size", [(900, 620), (1160, 800), (1920, 1080)])
def test_full_table(rec, n, size):
    layout = lay.default_layout(n)
    img = S.draw_table(_spec(), layout, size)
    r = rec.recognize(img, layout, n)
    s = r.state
    assert r.critical == []
    assert s.board == P("As 7c 2d Td") and list(s.player(1).cards) == P("Ah Kd")
    assert s.button == 3
    assert [p.seat for p in s.active] == [1, 3, 6]
    assert [p.seat for p in s.players if p.empty] == [5, *range(7, n + 1)]
    assert s.player(3).cards is None and s.player(3).bet == 25
    assert (s.player(1).stack, s.pot, s.big_blind) == (81.6, 37.5, 1.0)


def test_chips_need_blind(rec):
    layout = lay.default_layout(6)
    img = S.draw_table(_spec(bb=False), layout)
    r = rec.recognize(img, layout, 6)
    assert not r.state.bb_known and any("Ciega grande" in w for w in r.warnings)
    r = rec.recognize(img, layout, 6, big_blind=0.5, small_blind=0.25)
    assert r.state.bb_known and r.state.player(6).stack == 140


@pytest.mark.parametrize("f", range(min(4, len(S.FONTS))))
def test_auto_calibration(rec, f):
    """Mesa desplazada y con otra escala dentro de una captura mayor."""
    t = lay.Transform(0.72, 0.80, 0.21, 0.06)
    true = t.apply(lay.default_layout(8))
    img = S.draw_table(_spec(), true, (1600, 900), f=f)
    got = auto_calibrate(img, rec.clf)
    assert got is not None
    for a, b in ((got.sx, t.sx), (got.sy, t.sy), (got.dx, t.dx), (got.dy, t.dy)):
        assert a == pytest.approx(b, abs=0.02)
    r = rec.recognize(img, got.apply(lay.default_layout(8)), 8)
    assert r.critical == [] and list(r.state.player(1).cards) == P("Ah Kd")
    assert r.state.pot == 37.5 and r.state.button == 3


def test_auto_calibration_gives_up_preflop(rec):
    spec = _spec() | {"board": []}
    assert auto_calibrate(S.draw_table(spec, lay.default_layout(6)), rec.clf) is None


def test_critical_when_hero_cards_hidden(rec):
    layout = lay.default_layout(6)
    spec = _spec()
    spec["seats"][0]["cards"] = "back"
    assert (
        "No se pueden leer tus cartas."
        in rec.recognize(S.draw_table(spec, layout), layout, 6).critical
    )
    spec = _spec()
    spec["seats"][0]["cards"] = P("As Kd")  # duplicada con la mesa
    assert any("duplicada" in c for c in rec.recognize(
        S.draw_table(spec, layout), layout, 6).critical)  # fmt: skip


def test_covered_board_card_is_critical(rec):
    layout = lay.default_layout(6)
    img = S.draw_table(_spec(), layout)
    x0, y0, x1, y1 = lay.to_pixels(layout["board1"], img.shape[1], img.shape[0])
    img[y0:y1, x0:x1] = 200
    assert any("ilegible" in c for c in rec.recognize(img, layout, 6).critical)


def test_wrong_ocr_blocks_amount(rec, monkeypatch):
    """Si las dos lecturas del OCR discrepan, el importe queda desconocido."""
    o = Ocr()
    seq = iter([("$12.5", 0.9), ("$125", 0.9)])
    monkeypatch.setattr(o, "text", lambda *a: next(seq))
    assert o.amount(np.zeros((20, 60, 3), np.uint8))[0].value is None


def test_missing_ocr_degrades(rec, tmp_path):
    r = Recognizer(rec.clf, Ocr(tmp_path / "nada"))
    layout = lay.default_layout(6)
    out = r.recognize(S.draw_table(_spec(), layout), layout, 6)
    assert out.critical == [] and out.state.pot is None
    assert any("OCR" in w for w in out.warnings)


def test_learning_roundtrip(rec):
    clf = GlyphClassifier()
    r = read_card(S.on_felt(S.draw_card(P("Qh")[0], 70, 98)), clf)
    clf.learn("rank", "Q", r.glyphs["rank"].image)
    again = GlyphClassifier(clf.export())
    assert again.scores("rank", r.glyphs["rank"].image)["Q"] == pytest.approx(1, abs=1e-4)
    with pytest.raises(ValueError):
        clf.learn("rank", "Z", r.glyphs["rank"].image)


def test_layout_validation():
    good = lay.default_layout(6)
    assert lay.validate({k: list(v) for k, v in good.items()}, 6) == good
    assert lay.validate(good, 7) is None
    assert lay.validate(good | {"pot": [0, 0, -1, 1]}, 6) is None
    for n in (6, 7, 8, 9):  # nada se sale del fotograma
        for r in lay.default_layout(n).values():
            assert r[0] >= 0 and r[1] >= 0 and r[0] + r[2] <= 1 and r[1] + r[3] <= 1


def test_video_state_changes(rec, tmp_path):
    layout = lay.default_layout(6)
    base = _spec()
    stages = [base | {"board": P("As 7c 2d Td 3h")[:k]} for k in (0, 3, 4, 5)]
    path = str(tmp_path / "mano.avi")
    out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 20, (1160, 800))
    for s in stages:
        img = S.draw_table(s, layout)
        for _ in range(30):
            out.write(img)
    out.release()
    src = MediaSource(path)
    assert src.is_video and src.count == 120
    i, boards = 0, []
    while (j := next_change(src, i, layout)) is not None:
        i = j
        boards.append(len(rec.recognize(src.frame(i), layout, 6).state.board))
    assert boards == [3, 4, 5]
    back = next_change(src, i, layout, -1)
    assert len(rec.recognize(src.frame(back), layout, 6).state.board) == 4
    src.close()


def test_media_errors(tmp_path):
    for name in ("x.png", "x.mp4", "x.exe"):
        p = tmp_path / name
        p.write_bytes(b"no es multimedia")
        with pytest.raises(MediaError):
            MediaSource(p)
