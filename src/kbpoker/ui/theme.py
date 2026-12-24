"""Colores y hoja de estilo. La escala de probabilidad y la estrategia no comparten color."""

from PySide6.QtGui import QColor

# Escala de probabilidad de victoria (sección 4 del encargo)
SCALE = (
    (0.80, "#00C853"),  # verde intenso
    (0.60, "#8BE28B"),  # verde claro
    (0.40, "#FFD93B"),  # amarillo
    (0.20, "#FF9736"),  # naranja
    (0.00, "#FF5252"),  # rojo
)
# La recomendación usa un color ajeno a la escala para no sugerir bueno/malo.
ACTION = "#C9C2FF"
INK = "#101418"
FELT, FELT_EDGE = "#1C3B38", "#14292A"
TEXT, MUTED = "#EDF1F2", "#9FB0B2"


def win_color(p: float) -> QColor:
    """80–100 / 60–79 / 40–59 / 20–39 / 0–19, sobre el porcentaje entero mostrado."""
    shown = round(p * 100) / 100
    return QColor(next(c for lo, c in SCALE if shown >= lo - 1e-9))


QSS = f"""
QWidget {{ background: #171D20; color: {TEXT}; font-size: 13px; }}
QToolTip {{ background: #222A2E; color: {TEXT}; border: 1px solid #38444A; }}
QPushButton, QToolButton {{ background: #232C30; border: 1px solid #334046; border-radius: 6px;
  padding: 5px 12px; }}
QPushButton:hover, QToolButton:hover {{ background: #2D383D; }}
QPushButton:default {{ border-color: {ACTION}; }}
QPushButton:focus, QToolButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QKeySequenceEdit:focus {{ border: 1px solid {ACTION}; }}
QPushButton:disabled, QToolButton:disabled {{ color: #5C696D; }}
QToolButton#bar {{ background: transparent; border: 1px solid transparent; padding: 4px 9px; }}
QToolButton#bar:hover {{ background: #263035; }}
QToolButton#bar:focus {{ border-color: {ACTION}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QKeySequenceEdit {{ background: #1E2629;
  border: 1px solid #334046; border-radius: 5px; padding: 4px 6px; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 14px; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACTION}; }}
QMenu {{ background: #1E2629; border: 1px solid #334046; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: #2F3B40; }}
QMenu::item:disabled {{ color: #5C696D; }}
QLabel#hint {{ color: {MUTED}; }}
QLabel#error {{ color: #FF9A8D; }}
"""
