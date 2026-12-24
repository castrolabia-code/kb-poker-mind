"""Preferencias del usuario: lo único que la aplicación guarda en disco."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import numpy as np

SHORTCUTS = {
    "next": ("Paso siguiente", "Right"),
    "prev": ("Paso anterior", "Left"),
    "next_hand": ("Mano siguiente", "Ctrl+Right"),
    "prev_hand": ("Mano anterior", "Ctrl+Left"),
    "overlay": ("Mostrar u ocultar la capa", "Space"),
    "mode": ("Cambiar modo de recomendación", "M"),
    "open": ("Abrir archivo", "Ctrl+O"),
    "new": ("Nuevo escenario", "Ctrl+N"),
    "edit": ("Corregir datos", "E"),
    "move": ("Mover etiquetas", "P"),
    "pause": ("Pausar análisis", "Ctrl+P"),
    "settings": ("Configuración", "Ctrl+,"),
}
MODES = ("minimalista", "explicativo", "avanzado")
UNITS = ("bb", "fichas", "unidades")


@dataclass
class Settings:
    mode: str = "minimalista"
    unit: str = "bb"
    precision: str = "auto"
    style: str = "normal"
    # Capa
    overlay_enabled: bool = True
    opacity: int = 100  # % del texto
    box: bool = True  # recuadro translúcido tras los números
    box_opacity: int = 45
    auto_size: bool = True
    font_size: int = 22  # px, si auto_size es False
    show_hero: bool = True
    show_rivals: bool = True
    show_action: bool = True
    offsets: dict[str, list[float]] = field(default_factory=dict)
    # Supuestos
    rake_percent: float = 0.0
    rake_cap_bb: float = 0.0  # 0 = sin tope
    use_revealed: bool = False
    # Imágenes y video
    image_seats: int = 6
    image_sb: float = 0.0  # 0 = desconocida
    image_bb: float = 0.0
    pot_includes_bets: bool = True
    layouts: dict[str, dict[str, list[float]]] = field(default_factory=dict)
    # IA local opcional
    ai_enabled: bool = False
    ai_exe: str = ""
    ai_model: str = ""
    shortcuts: dict[str, str] = field(
        default_factory=lambda: {k: v[1] for k, v in SHORTCUTS.items()}
    )
    first_run: bool = True

    def sanitize(self) -> Settings:
        """Un archivo dañado o de otra versión nunca debe impedir el arranque."""
        ref = Settings()
        for f in fields(self):
            v, d = getattr(self, f.name), getattr(ref, f.name)
            ok = isinstance(v, bool) if isinstance(d, bool) else (
                isinstance(v, (int, float)) and not isinstance(v, bool)
                if isinstance(d, (int, float)) else isinstance(v, type(d))
            )  # fmt: skip
            if not ok:
                setattr(self, f.name, d)
        if self.mode not in MODES:
            self.mode = ref.mode
        if self.unit not in UNITS:
            self.unit = ref.unit
        if self.precision not in ("rapido", "equilibrado", "preciso", "auto"):
            self.precision = ref.precision
        if self.style not in ("ajustado", "normal", "suelto"):
            self.style = ref.style
        clamp = lambda v, lo, hi: type(v)(min(max(v, lo), hi))  # noqa: E731
        self.opacity = int(clamp(self.opacity, 20, 100))
        self.box_opacity = int(clamp(self.box_opacity, 0, 100))
        self.font_size = int(clamp(self.font_size, 9, 72))
        self.image_seats = int(clamp(self.image_seats, 6, 9))
        self.rake_percent = float(clamp(self.rake_percent, 0, 20))
        for name in ("rake_cap_bb", "image_sb", "image_bb"):
            setattr(self, name, max(0.0, float(getattr(self, name))))
        self.shortcuts = ref.shortcuts | {
            k: v for k, v in self.shortcuts.items() if k in SHORTCUTS and isinstance(v, str)
        }
        self.offsets = {
            k: v for k, v in self.offsets.items()
            if isinstance(v, list) and len(v) == 2
            and all(isinstance(x, (int, float)) and abs(x) <= 1 for x in v)
        }  # fmt: skip
        return self


def config_dir() -> Path:
    override = os.environ.get("KBPOKER_CONFIG_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "Castro Labs" / "KB POKER MIND"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "kb-poker-mind"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def load() -> Settings:
    try:
        raw = json.loads((config_dir() / "settings.json").read_text(encoding="utf-8"))
        known = {f.name for f in fields(Settings)}
        return Settings(**{k: v for k, v in raw.items() if k in known}).sanitize()
    except (OSError, ValueError, TypeError, AttributeError):
        return Settings()


def save(s: Settings) -> None:
    data = json.dumps(asdict(s), ensure_ascii=False, indent=1).encode("utf-8")
    _write(config_dir() / "settings.json", data)


def load_glyphs() -> dict[str, np.ndarray]:
    """Símbolos aprendidos de las correcciones del usuario."""
    try:
        with np.load(config_dir() / "glyphs.npz") as z:
            return {k: z[k] for k in z.files if z[k].shape[1:] == (32, 32)}
    except (OSError, ValueError, KeyError):
        return {}


def save_glyphs(glyphs: dict[str, np.ndarray]) -> None:
    import io

    buf = io.BytesIO()
    np.savez_compressed(buf, **glyphs)
    _write(config_dir() / "glyphs.npz", buf.getvalue())
