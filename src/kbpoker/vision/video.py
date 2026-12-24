"""Imágenes y videos importados. Los fotogramas solo viven en memoria."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .layout import Rect, crop

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
VIDEO_EXT = {".mp4", ".mkv", ".avi", ".mov", ".webm"}
MAX_SIDE = 2560


class MediaError(ValueError):
    pass


def _limit(img: np.ndarray) -> np.ndarray:
    k = MAX_SIDE / max(img.shape[:2])
    return cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else img


class MediaSource:
    """Acceso uniforme por índice; una imagen es un video de un fotograma."""

    def __init__(self, path: str | Path) -> None:
        p = Path(path)
        ext = p.suffix.lower()
        self._cap: cv2.VideoCapture | None = None
        self._pos = -1
        if ext in IMAGE_EXT:
            data = np.fromfile(p, np.uint8)  # admite rutas con acentos en Windows
            img = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
            if img is None:
                raise MediaError("No se pudo leer la imagen.")
            self._still = _limit(img)
            self.count, self.fps = 1, 1.0
        elif ext in VIDEO_EXT:
            self._still = None
            self._cap = cv2.VideoCapture(str(p))
            self.count = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT))
            self.fps = self._cap.get(cv2.CAP_PROP_FPS) or 25.0
            if not self._cap.isOpened() or self.count < 1:
                self.close()
                raise MediaError("No se pudo abrir el video.")
        else:
            raise MediaError(f"Formato no admitido: {ext or p.name}")

    @property
    def is_video(self) -> bool:
        return self._cap is not None

    def frame(self, index: int) -> np.ndarray:
        if self._still is not None:
            return self._still
        if self._cap is None:
            raise MediaError("El video está cerrado.")
        index = min(max(index, 0), self.count - 1)
        # Avanzar decodificando es más rápido que reposicionar para saltos cortos.
        if not 0 <= index - self._pos - 1 <= 60:
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, index)
            self._pos = index - 1
        while self._pos < index - 1 and self._cap.grab():
            self._pos += 1
        ok, img = self._cap.read()
        if not ok:
            self._pos = -10_000
            raise MediaError("Fotograma ilegible.")
        self._pos = index
        return _limit(img)

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None


def signature(img: np.ndarray, layout: dict[str, Rect]) -> dict[str, np.ndarray]:
    """Miniaturas de las zonas relevantes para detectar cambios de estado."""
    out = {}
    for name, r in layout.items():
        if name.endswith(".button"):
            continue
        c = crop(img, r)
        if c.size:
            g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)
            out[name] = cv2.resize(g, (12, 12), interpolation=cv2.INTER_AREA).astype(np.int16)
    return out


def changed(a: dict[str, np.ndarray], b: dict[str, np.ndarray], thr: float = 7.0) -> list[str]:
    return [k for k in a if k in b and float(np.abs(a[k] - b[k]).mean()) > thr]


def next_change(
    src: MediaSource, start: int, layout: dict[str, Rect], direction: int = 1, cancelled=None
) -> int | None:
    """Primer fotograma ESTABLE cuyo contenido difiere del actual; None si no hay."""
    step = max(1, round(src.fps / 4))
    ref = signature(src.frame(start), layout)
    prev = None
    i = start + direction * step
    while 0 <= i < src.count:
        if cancelled is not None and cancelled():
            return None
        try:
            sig = signature(src.frame(i), layout)
        except MediaError:
            return None
        # Estable: dos muestras consecutivas iguales (evita animaciones a medias).
        if prev is not None and changed(ref, sig) and not changed(prev, sig):
            return i
        prev = sig
        i += direction * step
    return None
