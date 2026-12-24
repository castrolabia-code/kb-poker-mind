"""OCR de importes con Tesseract en proceso. Se carga al primer uso y se puede liberar."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

_NUMBER = re.compile(r"\d[\d.,]*")
_ALL_IN = re.compile(r"\ball\s*-?\s*in\b", re.I)


@dataclass
class Amount:
    value: float | None
    in_bb: bool = False
    all_in: bool = False


def parse_number(text: str) -> float | None:
    """'1,234.50' → 1234.5; '12,5' → 12.5; formatos imposibles → None."""
    t = text.strip(".,")
    if not t:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", t):
        return float(t)
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", t):
        return float(t.replace(",", ""))
    if re.fullmatch(r"\d{1,3}(\.\d{3})+,\d+", t):
        return float(t.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d+,\d{1,2}", t):
        return float(t.replace(",", "."))
    return None


def parse_amount(text: str) -> Amount:
    """Interpreta un único importe. Si hay cero o varios, el valor es desconocido."""
    t = " ".join(text.split())
    if _ALL_IN.search(t) and not re.search(r"\d", t):
        return Amount(0.0, all_in=True)
    t = re.sub(r"(?<=\d)\s+(?=[.,]\d)|(?<=[.,])\s+(?=\d)", "", t)
    found = list(_NUMBER.finditer(t))
    if len(found) != 1:
        return Amount(None)
    m = found[0]
    before, after = t[: m.start()], t[m.end() :].strip()
    # Una letra pegada al número (l2, S50) indica un dígito mal leído.
    if before and before[-1].isalpha():
        return Amount(None)
    value = parse_number(m[0])
    if value is None:
        return Amount(None)
    unit = re.match(r"(bb|k|m)?\b", after, re.I)
    if after and unit is None:
        return Amount(None)
    u = (unit[1] or "").lower() if unit else ""
    rest = after[len(u) :].strip(" .,)]")
    if rest and any(ch.isalnum() for ch in rest):
        return Amount(None)
    return Amount(value * {"k": 1e3, "m": 1e6}.get(u, 1), in_bb=u == "bb")


def prepare(img: np.ndarray, height: int = 64) -> np.ndarray | None:
    """Texto oscuro sobre fondo claro, escala fija y margen. None si no hay contraste."""
    if img.size == 0 or min(img.shape[:2]) < 6:
        return None
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    if np.percentile(g, 99) - np.percentile(g, 5) < 40 and g.max() - g.min() < 60:
        return None
    k = height / g.shape[0]
    g = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    g = cv2.normalize(g, None, 0, 255, cv2.NORM_MINMAX)
    if np.median(g) < 127:
        g = 255 - g
    return cv2.copyMakeBorder(g, 16, 16, 20, 20, cv2.BORDER_CONSTANT, value=int(np.median(g)))


class OcrUnavailable(RuntimeError):
    pass


class Ocr:
    def __init__(self, tessdata: Path | None = None) -> None:
        self._dir = tessdata or Path(__file__).parent.parent / "data" / "tessdata"
        self._api = None

    def _get(self):
        if self._api is None:
            try:
                import tesserocr

                self._api = tesserocr.PyTessBaseAPI(
                    path=str(self._dir), lang="eng", psm=tesserocr.PSM.SINGLE_LINE
                )
            except (ImportError, RuntimeError) as exc:
                raise OcrUnavailable(f"No se pudo iniciar el OCR: {exc}") from exc
        return self._api

    def release(self) -> None:
        if self._api is not None:
            self._api.End()
            self._api = None

    def text(self, img: np.ndarray, whitelist: str = "") -> tuple[str, float]:
        g = prepare(img)
        if g is None:
            return "", 0.0
        api = self._get()
        api.SetVariable("tessedit_char_whitelist", whitelist)
        g = np.ascontiguousarray(g)
        api.SetImageBytes(g.tobytes(), g.shape[1], g.shape[0], 1, g.shape[1])
        api.SetSourceResolution(150)
        out = api.GetUTF8Text().strip()
        return out, max(0.0, api.MeanTextConf() / 100)

    def amount(self, img: np.ndarray) -> tuple[Amount, float, str]:
        """(importe, confianza, texto). Dos lecturas deben coincidir para confiar."""
        free, c1 = self.text(img)
        if not free:
            return Amount(None), 0.0, ""
        a = parse_amount(free)
        if a.all_in:
            return a, c1, free
        strict, c2 = self.text(img, "0123456789.,$€£¥BKMbk ")
        b = parse_amount(strict)
        if a.value is not None and a.value == b.value:
            return Amount(a.value, a.in_bb or b.in_bb), max(c1, c2), free
        if a.value is not None and b.value is None:
            return a, min(c1, 0.55), free
        if b.value is not None and a.value is None:
            return b, min(c2, 0.45), strict
        return Amount(None), 0.0, free
