import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QMouseEvent

from kbpoker import app as appmod
from kbpoker import config
from kbpoker.core.cards import parse_cards
from kbpoker.core.state import Action, StateError
from kbpoker.strategy import local_ai
from kbpoker.ui import theme
from kbpoker.ui.editor import Editor, blank_state
from kbpoker.ui.settings_dialog import SettingsDialog
from kbpoker.vision.layout import Transform, default_layout
from tests import synth as S
from tests.hands import CASH_6MAX, THREE_WAY_ALLIN, UNFINISHED
from tests.test_vision import _spec
from tests.uihelp import compose, pump, settle


@pytest.fixture(scope="session")
def qapp():
    return appmod.make_app(["test"])


@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("KBPOKER_CONFIG_DIR", str(tmp_path / "cfg"))
    w = appmod.Player()
    w.resize(1120, 806)
    w.show()
    pump()
    yield w
    w.shutdown()
    w.close()


@pytest.fixture
def hand_file(tmp_path):
    p = tmp_path / "manos.txt"
    p.write_text(CASH_6MAX + "\n\n" + THREE_WAY_ALLIN, encoding="utf-8")
    return str(p)


def labels(w):
    return {x.key: x for x in w.overlay.labels}


def test_color_scale():
    got = [
        theme.win_color(p).name().upper()
        for p in (1, 0.8, 0.79, 0.6, 0.59, 0.4, 0.39, 0.2, 0.19, 0)
    ]
    g, lg, y, o, r = (c.upper() for _, c in theme.SCALE)
    assert got == [g, g, lg, lg, y, y, o, o, r, r]
    # El color coincide siempre con el entero mostrado (79.6 % se muestra como 80 %).
    assert theme.win_color(0.796).name().upper() == g
    assert theme.ACTION not in {c for _, c in theme.SCALE}


def test_replay_updates_overlay(win, hand_file):
    win.open_path(hand_file)
    settle(win)
    lb = labels(win)
    assert {"hero", "seat3", "action"} == set(lb) and win.overlay.isVisible()
    assert lb["seat3"].lines[0].text.startswith("≈") and not lb["hero"].lines[0].text.startswith(
        "≈"
    )
    first = lb["hero"].lines[0].text
    for _ in range(3):
        win.step(1)
    settle(win)
    assert len(win.state.board) == 3 and labels(win)["hero"].lines[0].text != first
    while win.step_i < len(win.hands[0].steps) - 1:
        win.step(1)
    settle(win)
    lb = labels(win)
    assert "action" not in lb and lb["hero"].lines[0].text == "100%"
    assert lb["seat3"].lines[0].text == "0%"  # cartas ya mostradas: dato, no estimación


def test_modes_and_visibility(win, hand_file):
    win.open_path(hand_file)
    settle(win)
    assert len(labels(win)["action"].lines) == 1
    win.cycle_mode()
    assert len(labels(win)["action"].lines) > 1
    win.cycle_mode()
    assert "detail" in labels(win)
    win.settings.show_rivals = False
    win.setting_changed("show_rivals")
    assert "seat3" not in labels(win)
    win.toggle_overlay()
    assert not win.overlay.isVisible()
    win.toggle_overlay()
    assert win.overlay.isVisible()


def test_overlay_is_click_through_and_follows(win, hand_file):
    win.open_path(hand_file)
    settle(win)
    f = win.overlay.windowFlags()
    assert f & Qt.WindowType.WindowTransparentForInput and f & Qt.WindowType.FramelessWindowHint
    assert win.overlay.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    win.move(120, 60)
    win.resize(900, 640)
    pump()
    assert win.overlay.size() == win.canvas.size()
    assert win.overlay.pos() == win.canvas.mapToGlobal(win.canvas.rect().topLeft())
    win.hide()
    assert not win.overlay.isVisible()


@pytest.mark.parametrize("size", [(520, 400), (1120, 806), (1920, 1040), (2560, 1400)])
def test_labels_stay_inside_at_any_size(win, hand_file, size):
    win.settings.mode = "avanzado"
    win.resize(*size)
    win.open_path(hand_file)
    settle(win)
    area = win.overlay.rect().toRectF().adjusted(-1, -1, 1, 1)
    for lb in win.overlay.labels:
        assert area.contains(lb.rect), lb.key
    hero, act = labels(win)["hero"].rect, labels(win)["action"].rect
    assert not hero.intersects(act)


def test_manual_position_persists(win, hand_file):
    win.open_path(hand_file)
    settle(win)
    win.toggle_move()
    assert not win.overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput
    r0 = QRectF(labels(win)["hero"].rect)  # copia: arrastrar modifica el original
    a, b = r0.center(), r0.center() + QPointF(60, -40)
    for kind, pos in ((QEvent.Type.MouseButtonPress, a), (QEvent.Type.MouseMove, b),
                      (QEvent.Type.MouseButtonRelease, b)):  # fmt: skip
        btn = Qt.MouseButton.LeftButton
        e = QMouseEvent(
            kind, pos, win.overlay.mapToGlobal(pos), btn, btn, Qt.KeyboardModifier.NoModifier
        )
        qapp_send(win.overlay, e)
    win.toggle_move()
    r1 = labels(win)["hero"].rect
    assert r1.center().x() - r0.center().x() == pytest.approx(60, abs=1)
    win._write_settings()
    assert "6:hero" in config.load().offsets


def qapp_send(w, e):
    from PySide6.QtCore import QCoreApplication

    QCoreApplication.sendEvent(w, e)


def test_unfinished_hand_shows_error(win, tmp_path, monkeypatch):
    p = tmp_path / "x.txt"
    p.write_text(UNFINISHED, encoding="utf-8")
    msgs = []
    monkeypatch.setattr(appmod.QMessageBox, "warning", lambda *a: msgs.append(a[2]))
    win.open_path(str(p))
    assert "no está terminada" in msgs[0] and win.state is None


@pytest.mark.skipif(not S.FONTS, reason="sin tipografías")
def test_image_pipeline_and_correction(win, tmp_path, monkeypatch):
    import cv2

    lay = Transform(0.8, 0.85, 0.1, 0.05).apply(default_layout(6))
    path = tmp_path / "captura ñ.png"
    cv2.imencode(".png", S.draw_table(_spec(), lay, (1500, 900)))[1].tofile(str(path))
    win.open_path(str(path))
    settle(win)
    assert "6" in win.settings.layouts and labels(win)["hero"] and labels(win)["action"]

    # Carta propia tapada: se detiene el cálculo y se pide corrección.
    spec = _spec()
    spec["seats"][0]["cards"] = "back"
    cv2.imencode(".png", S.draw_table(spec, lay, (1500, 900)))[1].tofile(str(path))
    win.open_path(str(path))
    settle(win)
    assert win.overlay.labels == [] and "Corregir" in win.status.text()

    def fake_exec(dlg):
        dlg.rows[0][4].setText("Ah Kd")
        dlg._accept()
        return dlg.result_state is not None

    monkeypatch.setattr(Editor, "exec", fake_exec)
    win.edit()
    settle(win)
    assert "hero" in labels(win)


def test_editor_validation(qapp):
    e = Editor(blank_state(6))
    e._accept()
    assert e.result_state is None and "Faltan las cartas" in e.error.text()
    e.rows[0][4].setText("Ah Ah")
    e._accept()
    assert "duplicada" in e.error.text()
    e.rows[0][4].setText("Ah Kd")
    e.board.setText("Ah 7c 2d")
    e._accept()
    assert "duplicada" in e.error.text()
    e.board.setText("")
    e.pot.setText("0.2")
    with pytest.raises(StateError):
        e.build()
    e.pot.setText("")
    e.rows[1][5].setText("22+, AK")
    s = e.build()
    assert s.pot is None and s.range_overrides == {2: "22+, AK"}


def test_range_edit_keeps_history(qapp):
    from kbpoker.core.history import parse_text

    st = next(s for s in parse_text(CASH_6MAX)[0][0].steps if s.to_act == 3 and s.board)
    e = Editor(st)
    e.rows[5][5].setText("QQ+, AK")
    e._accept()
    assert e.only_ranges and e.result_state.history == st.history


def test_pause_and_shortcuts(win, hand_file):
    win.toggle_pause()
    win.open_path(hand_file)
    settle(win)
    assert win.overlay.labels == []
    win.toggle_pause()
    settle(win)
    assert win.overlay.labels
    win.settings.shortcuts["next"] = "F8"
    win.setting_changed("shortcuts")
    assert win.shortcuts["next"].key().toString() == "F8"


def test_settings_dialog_and_shortcut_clash(qapp):
    s, seen = config.Settings(), []
    d = SettingsDialog(s, seen.append)
    d._edits["next"].setKeySequence(s.shortcuts["prev"])
    d._key_changed("next")
    assert "ya se usa" in d.key_error.text() and s.shortcuts["next"] == "Right"
    d._set("opacity", 60)
    assert s.opacity == 60 and seen == ["opacity"]


def test_rapid_stepping_only_last_result(win, hand_file):
    win.open_path(hand_file)
    for _ in range(6):
        win.step(1)
    settle(win)
    assert win.overlay._args[0] is win.state


def test_config_survives_corruption(tmp_path, monkeypatch):
    monkeypatch.setenv("KBPOKER_CONFIG_DIR", str(tmp_path))
    f = tmp_path / "settings.json"
    for bad in ("{", "[]", '{"opacity": "x", "mode": 3, "shortcuts": [], "offsets": {"a": 1}}'):
        f.write_text(bad, encoding="utf-8")
        assert config.load().opacity == 100 and config.load().mode == "minimalista"
    s = config.Settings(opacity=500, image_seats=3)
    config.save(s)
    assert config.load().opacity == 100 and config.load().image_seats == 6
    assert set(json.loads(f.read_text("utf-8"))) == set(vars(s))


def test_local_ai_guard(tmp_path):
    facts = "FOLD — Retirarse. Igualar exige 38 % de equity y se estima 35 %."
    assert local_ai.validate("Conviene retirarse: necesitas 38 % y solo tienes 35 %.", facts)
    assert local_ai.validate("Conviene retirarse: tienes un 41 % de equity.", facts) is None
    assert local_ai.validate("Mejor haz RAISE porque tienes 38 % de equity.", facts) is None
    assert local_ai.explain("no-existe", "tampoco", facts) is None
    assert Action.FOLD.value in facts


@pytest.mark.parametrize("scale", ["1", "1.25", "1.5", "2"])
def test_dpi_scaling(tmp_path, scale):
    """Proceso aparte con cada escala: visión y capa sobre la mesa ampliada."""
    env = os.environ | {
        "QT_SCALE_FACTOR": scale, "KBPOKER_CONFIG_DIR": str(tmp_path),
        "PYTHONPATH": str(Path(__file__).parent.parent / "src"),
    }  # fmt: skip
    if sys.platform == "win32":  # «offscreen» no carga las tipografías de Windows
        env["QT_QPA_PLATFORM"] = "windows"
    out = tmp_path / "r.json"
    subprocess.run([sys.executable, "-m", "kbpoker", "--self-test", str(out)], env=env, timeout=90)
    r = json.loads(out.read_text("utf-8"))
    assert r["correcto"], json.dumps(r, ensure_ascii=False, indent=1)


def test_compose_not_blank(win, hand_file):
    win.open_path(hand_file)
    settle(win)
    img = compose(win).toImage()
    c = labels(win)["hero"].rect.center().toPoint() + win.canvas.pos()
    colors = {
        img.pixelColor(c.x() + dx, c.y() + dy).name()
        for dx in range(-20, 20)
        for dy in range(-6, 6)
    }
    assert theme.win_color(0.61).name() in colors


def test_new_scenario_flow(win, monkeypatch):
    def fake_exec(dlg):
        dlg.rows[0][4].setText("Ah Ad")
        dlg._accept()
        return True

    monkeypatch.setattr(Editor, "exec", fake_exec)
    win.new_scenario()
    settle(win)
    assert list(win.state.player(1).cards) == parse_cards("Ah Ad")
    assert "RAISE" in labels(win)["action"].lines[0].text
