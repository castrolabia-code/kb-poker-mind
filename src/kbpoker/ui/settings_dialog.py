"""Ventana de configuración, separada de la capa. Los cambios se ven al momento."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from kbpoker.config import SHORTCUTS, Settings


class SettingsDialog(QDialog):
    def __init__(self, s: Settings, on_change: Callable[[str], None], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Configuración")
        self.s, self.on_change = s, on_change
        tabs = QTabWidget()
        for title, page in (
            ("Capa", self._overlay()), ("Análisis", self._analysis()),
            ("Imágenes", self._images()), ("Atajos", self._keys()), ("IA local", self._ai()),
        ):  # fmt: skip
            tabs.addTab(page, title)
        v = QVBoxLayout(self)
        v.addWidget(tabs)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(close)
        v.addLayout(h)
        self.resize(460, 440)

    # --- ayudas
    def _set(self, name: str, value) -> None:
        if getattr(self.s, name) != value:
            setattr(self.s, name, value)
            self.on_change(name)

    def _check(self, name: str, text: str) -> QCheckBox:
        w = QCheckBox(text)
        w.setChecked(getattr(self.s, name))
        w.toggled.connect(lambda v: self._set(name, v))
        return w

    def _combo(self, name: str, items: list[tuple[str, object]]) -> QComboBox:
        w = QComboBox()
        for text, val in items:
            w.addItem(text, val)
        w.setCurrentIndex(max(0, w.findData(getattr(self.s, name))))
        w.currentIndexChanged.connect(lambda: self._set(name, w.currentData()))
        return w

    def _slider(self, name: str, lo: int, hi: int) -> QSlider:
        w = QSlider(Qt.Orientation.Horizontal)
        w.setRange(lo, hi)
        w.setValue(getattr(self.s, name))
        w.valueChanged.connect(lambda v: self._set(name, v))
        return w

    def _double(self, name: str, hi: float, suffix="", zero="", step=0.5) -> QDoubleSpinBox:
        w = QDoubleSpinBox()
        w.setRange(0, hi)
        w.setSingleStep(step)
        w.setSuffix(suffix)
        if zero:
            w.setSpecialValueText(zero)
        w.setValue(getattr(self.s, name))
        w.valueChanged.connect(lambda v: self._set(name, v))
        return w

    @staticmethod
    def _hint(text: str) -> QLabel:
        lb = QLabel(text)
        lb.setObjectName("hint")
        lb.setWordWrap(True)
        return lb

    @staticmethod
    def _page() -> tuple[QWidget, QFormLayout]:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(6, 14, 6, 6)
        f.setVerticalSpacing(10)
        return w, f

    # --- páginas
    def _overlay(self) -> QWidget:
        w, f = self._page()
        f.addRow("Modo", self._combo("mode", [
            ("Minimalista: porcentaje y acción", "minimalista"),
            ("Explicativo: añade una frase", "explicativo"),
            ("Avanzado: importes, EV y supuestos", "avanzado")]))  # fmt: skip
        f.addRow("Mostrar", self._check("show_hero", "Tu porcentaje"))
        f.addRow("", self._check("show_rivals", "Porcentajes de los rivales"))
        f.addRow("", self._check("show_action", "Acción sugerida"))
        auto = self._check("auto_size", "Tamaño de texto automático")
        size = QSpinBox()
        size.setRange(9, 72)
        size.setSuffix(" px")
        size.setValue(self.s.font_size)
        size.setEnabled(not self.s.auto_size)
        size.valueChanged.connect(lambda v: self._set("font_size", v))
        auto.toggled.connect(lambda v: size.setEnabled(not v))
        f.addRow("Texto", auto)
        f.addRow("", size)
        f.addRow("Opacidad", self._slider("opacity", 20, 100))
        f.addRow("Recuadro", self._check("box", "Fondo translúcido tras los números"))
        f.addRow("Opacidad del recuadro", self._slider("box_opacity", 0, 100))
        reset = QPushButton("Restablecer posición de las etiquetas")
        reset.clicked.connect(self._reset_offsets)
        f.addRow("", reset)
        return w

    def _reset_offsets(self) -> None:
        self.s.offsets.clear()
        self.on_change("offsets")

    def _analysis(self) -> QWidget:
        w, f = self._page()
        f.addRow("Precisión", self._combo("precision", [
            ("Automática", "auto"), ("Rápida", "rapido"),
            ("Equilibrada", "equilibrado"), ("Precisa", "preciso")]))  # fmt: skip
        f.addRow("Importes en", self._combo("unit", [
            ("Ciegas grandes", "bb"), ("Fichas", "fichas"), ("Unidades", "unidades")]))  # fmt: skip
        f.addRow("Estilo supuesto de los rivales", self._combo("style", [
            ("Ajustado", "ajustado"), ("Normal", "normal"), ("Suelto", "suelto")]))  # fmt: skip
        f.addRow("Rake", self._double("rake_percent", 20, " %"))
        f.addRow("Tope del rake", self._double("rake_cap_bb", 100, " BB", "Sin tope"))
        f.addRow(
            "", self._check("use_revealed", "Usar desde el inicio las cartas mostradas al final")
        )
        f.addRow(self._hint(
            "Sin esa opción, las cartas de los rivales se tratan como desconocidas hasta que se "
            "muestran, y su porcentaje lleva el signo ≈."))  # fmt: skip
        return w

    def _images(self) -> QWidget:
        w, f = self._page()
        f.addRow("Mesa", self._combo("image_seats", [(f"{n} jugadores", n) for n in (6, 7, 8, 9)]))
        f.addRow("Ciega pequeña", self._double("image_sb", 1e6, "", "Desconocida"))
        f.addRow("Ciega grande", self._double("image_bb", 1e6, "", "Desconocida"))
        f.addRow(
            "", self._check("pot_includes_bets", "El bote mostrado incluye las apuestas en curso")
        )
        f.addRow(self._hint(
            "Las ciegas no hacen falta si la imagen muestra los importes en BB. Para ajustar las "
            "zonas de lectura, abre una imagen y pulsa «Calibrar»."))  # fmt: skip
        return w

    def _keys(self) -> QWidget:
        w, f = self._page()
        f.setVerticalSpacing(6)
        self.key_error = self._hint("Funcionan cuando la ventana del reproductor está activa.")
        self._edits = {}
        for key, (title, _) in SHORTCUTS.items():
            e = QKeySequenceEdit(QKeySequence(self.s.shortcuts[key]))
            e.setMaximumSequenceLength(1)
            e.editingFinished.connect(lambda k=key: self._key_changed(k))
            self._edits[key] = e
            f.addRow(title, e)
        f.addRow(self.key_error)
        return w

    def _key_changed(self, key: str) -> None:
        seq = self._edits[key].keySequence().toString()
        clash = next((k for k, v in self.s.shortcuts.items() if v == seq and k != key), None)
        if seq and clash:
            self.key_error.setText(f"«{seq}» ya se usa en «{SHORTCUTS[clash][0]}».")
            self._edits[key].setKeySequence(QKeySequence(self.s.shortcuts[key]))
            return
        self.key_error.setText("Funcionan cuando la ventana del reproductor está activa.")
        if self.s.shortcuts[key] != seq:
            self.s.shortcuts[key] = seq
            self.on_change("shortcuts")

    def _ai(self) -> QWidget:
        w, f = self._page()
        f.addRow(self._hint(
            "Opcional. Las explicaciones ya funcionan sin IA. Si tienes llama.cpp y un modelo GGUF, "
            "la aplicación puede usarlos para redactar la frase del modo explicativo. Nunca calcula "
            "probabilidades y se descarta su texto si añade alguna cifra. Un modelo puede ocupar "
            "varios GB de RAM mientras responde."))  # fmt: skip
        f.addRow("", self._check("ai_enabled", "Usar un modelo local para redactar"))
        f.addRow("llama-cli", self._path("ai_exe", "Ejecutable (llama-cli*)"))
        f.addRow("Modelo", self._path("ai_model", "Modelo GGUF (*.gguf)"))
        return w

    def _path(self, name: str, filt: str) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        e = QLineEdit(getattr(self.s, name))
        e.editingFinished.connect(lambda: self._set(name, e.text().strip()))
        b = QPushButton("Elegir…")

        def pick() -> None:
            path, _ = QFileDialog.getOpenFileName(self, "Elegir archivo", e.text(), filt)
            if path:
                e.setText(path)
                self._set(name, path)

        b.clicked.connect(pick)
        h.addWidget(e, 1)
        h.addWidget(b)
        return w
