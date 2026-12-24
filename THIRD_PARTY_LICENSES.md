# Componentes de terceros

## Incluidos en el instalador

| Componente | Licencia | Origen |
|---|---|---|
| Python | PSF-2.0 | https://github.com/python/cpython |
| NumPy | BSD-3-Clause | https://github.com/numpy/numpy |
| OpenCV | Apache-2.0 | https://github.com/opencv/opencv |
| FFmpeg (dentro de opencv-python) | LGPL-2.1-or-later | https://github.com/opencv/opencv-python |
| Qt 6 / PySide6 / Shiboken6 | LGPL-3.0 | https://code.qt.io/cgit/pyside/pyside-setup.git |
| Tesseract OCR | Apache-2.0 | https://github.com/tesseract-ocr/tesseract |
| tessdata_fast (`eng`) | Apache-2.0 | https://github.com/tesseract-ocr/tessdata_fast |
| Leptonica | BSD-2-Clause | https://github.com/DanBloomberg/leptonica |
| tesserocr | MIT | https://github.com/sirfz/tesserocr |
| PyInstaller (cargador) | GPL-2.0 con excepción que permite distribuir aplicaciones propietarias | https://github.com/pyinstaller/pyinstaller |

Qt, PySide6 y FFmpeg se distribuyen como bibliotecas dinámicas separadas en la carpeta de
instalación (`_internal`), por lo que el usuario puede sustituirlas, como exige la LGPL. Los textos
de licencia que incluye cada paquete se copian en `_internal/licenses`.

Las plantillas de símbolos de `src/kbpoker/data/glyphs.npz` son mapas de 32×32 píxeles derivados de
tipografías con licencia abierta (véase `tools/build_card_templates.py`).

## Solo en desarrollo y pruebas (no se distribuyen)

pytest (MIT), ruff (MIT), psutil (BSD-3), treys (MIT), PokerKit (MIT), Pillow (MIT-CMU).
