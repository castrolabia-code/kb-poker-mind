"""Punto de entrada y controlador principal."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QLockFile, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from kbpoker import APP_NAME, VENDOR, __version__, config
from kbpoker.core.history import HistoryError, ReplayedHand, parse_file
from kbpoker.core.state import TableState
from kbpoker.stats.equity import EquityEngine, Precision
from kbpoker.stats.metrics import Rake
from kbpoker.strategy import explain, local_ai
from kbpoker.strategy.engine import AnalysisBlocked, AnalysisOptions, analyze
from kbpoker.ui import theme
from kbpoker.ui.canvas import Canvas
from kbpoker.ui.editor import Editor, blank_state
from kbpoker.ui.overlay import Overlay
from kbpoker.ui.settings_dialog import SettingsDialog
from kbpoker.ui.tasks import TaskRunner
from kbpoker.vision.layout import default_layout, validate

DATA = Path(__file__).parent / "data"
TEXT_EXT = {".txt", ".log"}
OPEN_FILTER = (
    "Manos finalizadas (*.txt *.log *.png *.jpg *.jpeg *.bmp *.webp *.mp4 *.mkv *.avi *.mov *.webm)"
)


class Player(QWidget):
    """Ventana del reproductor: lienzo y una barra fina."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.settings = config.load()
        self.engine = EquityEngine()
        self.canvas = Canvas()
        self.overlay = Overlay(self, self.settings)
        self.analysis_task = TaskRunner(self)
        self.media_task = TaskRunner(self)
        self.ai_task = TaskRunner(self)

        self.hands: list[ReplayedHand] = []
        self.hand_i = self.step_i = 0
        self.media = None  # MediaSource
        self.frame_i = 0
        self.recognizer = None
        self.recognition = None
        self.state: TableState | None = None
        self.skipped = 0
        self.paused = False
        self.calibrator = None
        self._settings_dialog: SettingsDialog | None = None

        self.status = QLabel("")
        self.status.setObjectName("hint")
        self.b_open = self._button("Abrir", self.open_dialog, "Abrir una mano finalizada")
        self.b_new = self._button("Escenario", self.new_scenario, "Crear un escenario a mano")
        self.b_edit = self._button("Corregir", self.edit, "Corregir datos o fijar rangos")
        self.b_cal = self._button("Calibrar", self.calibrate, "Ajustar las zonas de lectura")
        self.b_auto = self._button("Ajuste automático", self.auto_calibrate, "")
        self.b_done = self._button("Guardar zonas", self.finish_calibration, "")
        self.b_cancel = self._button("Cancelar", self.cancel_calibration, "")
        self.b_prev = self._button("◀", lambda: self.step(-1), "Paso anterior")
        self.b_next = self._button("▶", lambda: self.step(1), "Paso siguiente")
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 3, 6, 4)
        bar.setSpacing(2)
        for b in (self.b_open, self.b_new, self.b_edit, self.b_cal,
                  self.b_auto, self.b_done, self.b_cancel):  # fmt: skip
            bar.addWidget(b)
        bar.addWidget(self.status, 1)
        bar.addWidget(self.b_prev)
        bar.addWidget(self.b_next)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self.canvas, 1)
        v.addLayout(bar)

        self.canvas.unit = self.settings.unit
        self.canvas.resized.connect(self._sync_overlay)
        self.canvas.files_dropped.connect(self.open_path)
        self.overlay.offsets_changed.connect(self._save)
        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(self._write_settings)
        self._idle = QTimer(self, singleShot=True, interval=60_000)
        self._idle.timeout.connect(self._release_vision)
        self.actions_ = {
            "next": lambda: self.step(1), "prev": lambda: self.step(-1),
            "next_hand": lambda: self.go_hand(1), "prev_hand": lambda: self.go_hand(-1),
            "overlay": self.toggle_overlay, "mode": self.cycle_mode, "open": self.open_dialog,
            "new": self.new_scenario, "edit": self.edit, "move": self.toggle_move,
            "pause": self.toggle_pause, "settings": self.open_settings,
        }  # fmt: skip
        self.shortcuts: dict[str, QShortcut] = {}
        self._bind_shortcuts()
        self._refresh_bar()

    def _button(self, text: str, fn, tip: str) -> QToolButton:
        b = QToolButton()
        b.setObjectName("bar")
        b.setText(text)
        b.setToolTip(tip)
        b.setAccessibleName(tip or text)
        # Sin foco por teclado: Espacio y las flechas son atajos del reproductor.
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.clicked.connect(lambda: fn())
        return b

    def _bind_shortcuts(self) -> None:
        for name, fn in self.actions_.items():
            sc = self.shortcuts.get(name)
            if sc is None:
                sc = self.shortcuts[name] = QShortcut(self)
                sc.activated.connect(fn)
            sc.setKey(QKeySequence(self.settings.shortcuts[name]))

    # ------------------------------------------------------------- ventana
    def _sync_overlay(self) -> None:
        self.overlay.follow(self.canvas)
        if self.state is not None and self.overlay._args is not None:
            st, an, lay, _ = self.overlay._args
            self.overlay.set_analysis(st, an, lay, self.canvas.content_rect())

    def _overlay_visible(self) -> bool:
        return (
            self.settings.overlay_enabled and self.isVisible()
            and not self.isMinimized() and self.calibrator is None
        )  # fmt: skip

    def _show_overlay(self) -> None:
        if self._overlay_visible():
            self.overlay.follow(self.canvas)
            self.overlay.show()
        else:
            self.overlay.hide()

    def moveEvent(self, e) -> None:
        super().moveEvent(e)
        self._sync_overlay()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        QTimer.singleShot(0, self._show_overlay)

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self.overlay.hide()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.Type.WindowStateChange:
            QTimer.singleShot(0, self._show_overlay)

    def closeEvent(self, e) -> None:
        """Cerrar la ventana la oculta en la bandeja; «Salir» termina el programa."""
        if QSystemTrayIcon.isSystemTrayAvailable() and not getattr(self, "quitting", False):
            e.ignore()
            self.hide()
            self.analysis_task.cancel()
            return
        super().closeEvent(e)

    def shutdown(self) -> None:
        self.quitting = True
        for t in (self.analysis_task, self.media_task, self.ai_task):
            t.shutdown()
        if self.media:
            self.media.close()
        if self.recognizer:
            self.recognizer.release()
        self._write_settings()
        self.overlay.close()

    # ------------------------------------------------------- configuración
    def _save(self) -> None:
        self._save_timer.start()

    def _write_settings(self) -> None:
        try:
            config.save(self.settings)
        except OSError as exc:
            self.status.setText(f"No se pudo guardar la configuración: {exc}")

    def setting_changed(self, name: str) -> None:
        self._save()
        if name == "shortcuts":
            self._bind_shortcuts()
        elif name == "unit":
            self.canvas.unit = self.settings.unit
            self.canvas.update()
            self.overlay.rebuild()
        elif name in ("precision", "style", "rake_percent", "rake_cap_bb", "use_revealed"):
            self.analyze()
        elif name in ("image_seats", "image_sb", "image_bb", "pot_includes_bets"):
            if self.media:
                self.recognize()
        elif name.startswith("ai_") or name == "mode":
            self.overlay.rebuild()
            self._ask_ai()
        else:
            self.overlay.rebuild()

    def open_settings(self) -> None:
        if self._settings_dialog is None:
            self._settings_dialog = SettingsDialog(self.settings, self.setting_changed, self)
        self._settings_dialog.show()
        self._settings_dialog.raise_()
        self._settings_dialog.activateWindow()

    def toggle_overlay(self) -> None:
        self.settings.overlay_enabled = not self.settings.overlay_enabled
        self._save()
        self._show_overlay()

    def cycle_mode(self) -> None:
        i = config.MODES.index(self.settings.mode)
        self.settings.mode = config.MODES[(i + 1) % len(config.MODES)]
        self.status.setText(f"Modo {self.settings.mode}")
        self.setting_changed("mode")

    def toggle_move(self) -> None:
        on = not self.overlay.moving
        self.overlay.set_moving(on)
        self.status.setText("Arrastra las etiquetas. Repite el atajo al terminar." if on else "")
        if not on:
            self._describe()

    def toggle_pause(self) -> None:
        self.paused = not self.paused
        if self.paused:
            self.analysis_task.cancel()
            self.ai_task.cancel()
            self.overlay.clear()
            self.status.setText("Análisis en pausa")
        else:
            self.analyze()

    # ------------------------------------------------------------- entrada
    def open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Abrir mano finalizada", "", OPEN_FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> None:
        self.cancel_calibration()
        try:
            if Path(path).suffix.lower() in TEXT_EXT:
                hands, errors = parse_file(path)
                if not hands:
                    raise HistoryError(errors[0])
                self._close_media()
                self.hands, self.hand_i = hands, 0
                self.skipped = len(errors)
                self._show_hand()
            else:
                from kbpoker.vision.video import MediaSource  # carga diferida de OpenCV

                src = MediaSource(path)
                self._close_media()
                self.hands = []
                self.media, self.frame_i = src, 0
                self.recognize()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, APP_NAME, f"No se pudo abrir el archivo.\n\n{exc}")
        self._refresh_bar()
        self._show_overlay()

    def _close_media(self) -> None:
        self.media_task.cancel()
        self.analysis_task.cancel()
        if self.media:
            self.media.close()
        self.media = self.recognition = None

    def _release_vision(self) -> None:
        if self.recognizer and not self.media_task.busy:
            self.recognizer.release()

    def new_scenario(self) -> None:
        self._edit_state(blank_state(), new=True)

    # ------------------------------------------------------------ navegación
    def go_hand(self, d: int) -> None:
        if self.hands and 0 <= self.hand_i + d < len(self.hands):
            self.hand_i += d
            self._show_hand()

    def _show_hand(self) -> None:
        h = self.hands[self.hand_i]
        mine = [i for i, s in enumerate(h.steps) if s.to_act == s.hero]
        self.step_i = mine[0] if mine else 0
        self._show_step()

    def _show_step(self) -> None:
        self.state = self.hands[self.hand_i].steps[self.step_i]
        self.canvas.show_state(self.state)
        self._refresh_bar()
        self.analyze()

    def step(self, d: int) -> None:
        if self.calibrator is not None:
            return
        if self.hands:
            n = len(self.hands[self.hand_i].steps)
            if 0 <= self.step_i + d < n:
                self.step_i += d
                self._show_step()
            elif d > 0 and self.hand_i + 1 < len(self.hands):
                self.go_hand(1)
        elif self.media and self.media.is_video and not self.media_task.busy:
            self._seek(d)

    def _refresh_bar(self) -> None:
        cal = self.calibrator is not None
        video = self.media is not None and self.media.is_video
        for b in (self.b_open, self.b_new, self.b_edit):
            b.setVisible(not cal)
        self.b_edit.setEnabled(self.state is not None)
        self.b_cal.setVisible(self.media is not None and not cal)
        for b in (self.b_auto, self.b_done, self.b_cancel):
            b.setVisible(cal)
        for b in (self.b_prev, self.b_next):
            b.setVisible(bool(self.hands) or video)

    def _describe(self) -> None:
        if self.hands:
            h = self.hands[self.hand_i]
            t = f"Mano {self.hand_i + 1}/{len(self.hands)} · {h.steps[self.step_i].label}"
            if self.skipped:
                t += f" · {self.skipped} manos omitidas"
            if h.notes:
                t += " · " + h.notes[0]
            self.status.setText(t)
        elif self.media and self.media.is_video:
            sec = int(self.frame_i / self.media.fps)
            self.status.setText(f"{sec // 60}:{sec % 60:02d}")
        else:
            self.status.setText("")

    # --------------------------------------------------------------- visión
    def layout_(self, n: int) -> dict:
        if self.media is None:
            return default_layout(n)
        return validate(self.settings.layouts.get(str(n)), n) or default_layout(n)

    def _get_recognizer(self):
        if self.recognizer is None:
            from kbpoker.vision.cards import GlyphClassifier
            from kbpoker.vision.recognizer import Recognizer

            self.recognizer = Recognizer(GlyphClassifier(config.load_glyphs()))
        return self.recognizer

    def _vision_job(self, index: int, seek: int = 0):
        """Trabajo de lectura; se ejecuta entero en el hilo de visión."""
        s, media = self.settings, self.media
        n, layout = s.image_seats, self.layout_(s.image_seats)
        calibrated = str(n) in s.layouts
        bb, sb, incl = s.image_bb or None, s.image_sb or None, s.pot_includes_bets
        rec = self._get_recognizer()

        def job(token):
            from kbpoker.vision.recognizer import auto_calibrate
            from kbpoker.vision.video import next_change

            i = index
            if seek:
                i = next_change(media, index, layout, seek, lambda: token.cancelled)
                token.check()
                if i is None:
                    return None
            frame = media.frame(i)
            found = None
            if not calibrated:
                t = auto_calibrate(frame, rec.clf)
                if t is not None:
                    found = t.apply(default_layout(n))
            token.check()
            return i, frame, rec.recognize(frame, found or layout, n, bb, sb, incl), found, n

        return job

    def recognize(self) -> None:
        self._idle.start()
        self.status.setText("Leyendo la imagen…")
        self.media_task.run(self._vision_job(self.frame_i), self._recognized, self._media_error)

    def _seek(self, d: int) -> None:
        self._idle.start()
        self.status.setText("Buscando el siguiente cambio…" if d > 0 else "Buscando el anterior…")
        self.media_task.run(self._vision_job(self.frame_i, d), self._recognized, self._media_error)

    def _media_error(self, exc: Exception) -> None:
        self.overlay.clear()
        self.status.setText(f"Error de lectura: {exc}")

    def _recognized(self, out) -> None:
        if out is None:
            self.status.setText("No hay más cambios en el video.")
            return
        self.frame_i, frame, rec, found, n = out
        if found is not None:
            self.settings.layouts[str(n)] = {k: list(v) for k, v in found.items()}
            self._save()
        self.canvas.show_frame(frame)
        self.recognition, self.state = rec, rec.state
        self._refresh_bar()
        self.analyze()

    # ----------------------------------------------------------- calibración
    def calibrate(self) -> None:
        if self.media is None or self.calibrator is not None:
            return
        from kbpoker.ui.calibration import Calibrator

        self.calibrator = Calibrator(self.canvas, self.layout_(self.settings.image_seats))
        self.overlay.hide()
        self._refresh_bar()
        self.status.setText("Arrastra un asiento o la mesa. Con Mayús, una sola zona.")

    def auto_calibrate(self) -> None:
        from kbpoker.vision.recognizer import auto_calibrate

        t = auto_calibrate(self.media.frame(self.frame_i), self._get_recognizer().clf)
        if t is None:
            self.status.setText("Hacen falta al menos tres cartas comunitarias visibles.")
        else:
            self.calibrator.set_layout(t.apply(default_layout(self.settings.image_seats)))
            self.status.setText("Zonas ajustadas. Revisa el resultado y guarda.")

    def finish_calibration(self) -> None:
        lay = {k: list(v) for k, v in self.calibrator.layout_.items()}
        self.settings.layouts[str(self.settings.image_seats)] = lay
        self._save()
        self.cancel_calibration()
        self.recognize()

    def cancel_calibration(self) -> None:
        if self.calibrator is not None:
            self.calibrator.hide()
            self.calibrator.deleteLater()
            self.calibrator = None
            self._refresh_bar()
            self._describe()
            self._show_overlay()

    # ----------------------------------------------------------- corrección
    def edit(self) -> None:
        if self.state is None or self.calibrator is not None:
            return
        notes = [*self.recognition.critical, *self.recognition.warnings] if self.recognition else []
        self._edit_state(self.state, notes=notes)

    def _edit_state(self, state: TableState, new: bool = False, notes: list[str] = ()) -> None:
        dlg = Editor(state, self, notes)
        if not dlg.exec() or dlg.result_state is None:
            return
        s = dlg.result_state
        if new:
            self._close_media()
            self.hands = []
        elif self.hands:
            if dlg.only_ranges:  # los rangos valen para toda la mano
                for st in self.hands[self.hand_i].steps:
                    st.range_overrides = dict(s.range_overrides)
            else:
                self.hands[self.hand_i].steps[self.step_i] = s
        elif self.recognition:
            self._learn(s)
            self.recognition.critical, self.recognition.warnings = [], []
        self.state = s
        if self.media is None:
            self.canvas.show_state(s)
        self._refresh_bar()
        self._show_overlay()
        self.analyze()

    def _learn(self, s: TableState) -> None:
        """Las cartas corregidas enseñan sus símbolos al clasificador."""
        from kbpoker.core.cards import card_str

        rec, clf = self.recognition, self._get_recognizer().clf
        pairs = [(f"board{i}", c) for i, c in enumerate(s.board)]
        for p in s.players:
            if p.cards and s.hero == 1:
                pairs += [(f"seat{p.seat - 1}.card{i}", c) for i, c in enumerate(p.cards)]
        learned = False
        for name, card in pairs:
            read = rec.cards.get(name)
            if read is None or read.card == card or not read.face:
                continue
            for kind, label in zip(("rank", "suit"), card_str(card), strict=True):
                if kind in read.glyphs:
                    clf.learn(kind, label, read.glyphs[kind].image)
                    learned = True
        if learned:
            try:
                config.save_glyphs(clf.export())
            except OSError as exc:
                self.status.setText(f"No se pudo guardar lo aprendido: {exc}")

    # -------------------------------------------------------------- análisis
    def options(self) -> AnalysisOptions:
        s = self.settings
        cap = s.rake_cap_bb * (self.state.big_blind if self.state else 1) or float("inf")
        return AnalysisOptions(
            Precision(s.precision), Rake(s.rake_percent / 100, cap), s.style, s.use_revealed
        )

    def analyze(self) -> None:
        self.overlay.clear()
        self.ai_task.cancel()
        if self.state is None or self.paused:
            return
        if self.recognition and self.media and self.recognition.critical:
            self.analysis_task.cancel()
            self._blocked(self.recognition.critical)
            return
        self._describe()
        state, opt, engine = self.state, self.options(), self.engine
        self.analysis_task.run(
            lambda token: (state, analyze(state, engine, opt, token)),
            self._analyzed, self._analysis_error,
        )  # fmt: skip

    def _blocked(self, problems: list[str]) -> None:
        key = self.settings.shortcuts["edit"]
        self.status.setText(f"⚠ {' '.join(problems)} Pulsa Corregir ({key}).")
        self.status.setToolTip("\n".join(problems))

    def _analysis_error(self, exc: Exception) -> None:
        if isinstance(exc, AnalysisBlocked):
            self._blocked(exc.problems)
        else:
            self.status.setText(f"Error de cálculo: {exc}")

    def _analyzed(self, out) -> None:
        state, an = out
        if state is not self.state:
            return
        self.overlay.ai_text = None
        self.overlay.set_analysis(
            state, an, self.layout_(state.n_seats), self.canvas.content_rect()
        )
        self._show_overlay()
        self._ask_ai()

    def _ask_ai(self) -> None:
        s = self.settings
        if not (s.ai_enabled and s.mode != "minimalista" and self.overlay._args):
            return
        state, an = self.overlay._args[:2]
        if an.recommendation is None:
            return
        facts = f"{explain.action_text(an, s.unit)}. {explain.brief(an, state.hero)}"
        exe, model = s.ai_exe, s.ai_model

        def done(text: str | None) -> None:
            if text and self.overlay._args and self.overlay._args[1] is an:
                self.overlay.ai_text = text
                self.overlay.rebuild()

        self.ai_task.run(lambda _t: local_ai.explain(exe, model, facts), done, lambda _e: None)


class Tray(QSystemTrayIcon):
    def __init__(self, icon: QIcon, win: Player, app: QApplication) -> None:
        super().__init__(icon)
        self.win = win
        self.setToolTip(APP_NAME)
        m = QMenu()
        self._add(m, "Mostrar reproductor", self.show_window)
        self._add(m, "Abrir mano finalizada…", lambda: (self.show_window(), win.open_dialog()))
        self._add(m, "Nuevo escenario…", lambda: (self.show_window(), win.new_scenario()))
        m.addSeparator()
        self.a_overlay = self._add(m, "Capa visible", win.toggle_overlay, True)
        self.a_pause = self._add(m, "Pausar análisis", win.toggle_pause, True)
        m.addSeparator()
        self._add(m, "Configuración…", lambda: (self.show_window(), win.open_settings()))
        self._add(m, "Acerca de…", self.about)
        self._add(m, "Salir", app.quit)
        m.aboutToShow.connect(self._sync)
        self.menu = m
        self.setContextMenu(m)
        self.activated.connect(self._activated)

    @staticmethod
    def _add(m: QMenu, text: str, fn, checkable: bool = False) -> QAction:
        a = m.addAction(text)
        a.setCheckable(checkable)
        a.triggered.connect(lambda *_: fn())
        return a

    def _sync(self) -> None:
        self.a_overlay.setChecked(self.win.settings.overlay_enabled)
        self.a_pause.setChecked(self.win.paused)

    def _activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.show_window()

    def show_window(self) -> None:
        self.win.showNormal() if self.win.isMinimized() else self.win.show()
        self.win.raise_()
        self.win.activateWindow()

    def about(self) -> None:
        QMessageBox.about(
            self.win, APP_NAME,
            f"<b>{APP_NAME}</b> {__version__}<br>{VENDOR}<br><br>"
            "Análisis de manos finalizadas de Texas Hold'em No Limit. Las recomendaciones son "
            "aproximaciones basadas en rangos supuestos, no soluciones GTO de la mesa completa.",
        )  # fmt: skip


def make_app(argv: list[str]) -> QApplication:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(VENDOR)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setStyleSheet(theme.QSS)
    app.setWindowIcon(QIcon(str(DATA / "icon.ico")))
    return app


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    if "--self-test" in argv:
        from kbpoker.selftest import run

        return run(argv)
    app = make_app(argv)
    config.config_dir().mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(config.config_dir() / "app.lock"))
    if not lock.tryLock(100):
        QMessageBox.information(
            None, APP_NAME, "La aplicación ya está abierta. Búscala en la bandeja."
        )
        return 0
    win = Player()
    app.aboutToQuit.connect(win.shutdown)
    if QSystemTrayIcon.isSystemTrayAvailable():
        app.setQuitOnLastWindowClosed(False)
        win.tray = Tray(app.windowIcon(), win, app)
        win.tray.show()
    screen = app.primaryScreen().availableGeometry()
    w = min(1120, int(screen.width() * 0.85))
    win.resize(w, min(int(w / 1.45) + 34, int(screen.height() * 0.9)))
    win.show()
    if win.settings.first_run:
        win.settings.first_run = False
        win._save()
        QTimer.singleShot(300, win.open_settings)
    files = [a for a in argv[1:] if not a.startswith("-")]
    if files:
        win.open_path(files[0])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
