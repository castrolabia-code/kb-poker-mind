# KB POKER MIND

**by Castro Labs** · Windows 10/11 x64 · español · sin conexión

Analiza manos **finalizadas** de No Limit Hold'em (mesas de 6 a 9) y muestra, sobre las cartas de
cada jugador, su probabilidad de ganar junto con la acción sugerida.

Entradas: historiales de texto de GGPoker, imágenes, videos o escenarios escritos a mano.

- [Manual de uso](docs/MANUAL.md)
- [Informe de pruebas y limitaciones](docs/INFORME_PRUEBAS.md)
- [Arquitectura](docs/ARQUITECTURA.md) · [Cambios](CHANGELOG.md) · [Licencias de terceros](THIRD_PARTY_LICENSES.md)

## Instalador

`KB-POKER-MIND-Setup-x64.exe` se genera en cada ejecución de
[GitHub Actions](../../actions/workflows/build.yml), en el artefacto `KB-POKER-MIND-Setup-x64`,
junto con su SHA-256.

## Límites deliberados

No captura la pantalla, no lee ni controla otras aplicaciones, no automatiza nada y no usa la red.
La capa solo se ancla al reproductor propio. `tests/test_scope.py` lo comprueba en cada cambio.

## Desarrollo

Requiere Python 3.13.

```bash
pip install -r tools/requirements-dev.txt
```

```bash
PYTHONPATH=src python -m kbpoker
```

```bash
python -m pytest -n auto
```

En Windows, con Inno Setup 6 instalado, el instalador se compila con:

```bash
pyinstaller --noconfirm packaging/kbpoker.spec
```

```bash
ISCC /DAppVersion=1.0.0 packaging\installer.iss
```

| Herramienta | Para qué |
|---|---|
| `tools/benchmark.py` | Tiempo, CPU y memoria del motor |
| `tools/build_preflop_tables.py` | Regenera equities preflop y push/fold |
| `tools/build_card_templates.py` | Regenera las plantillas de símbolos |
| `tools/test_installer.ps1` | Instala, ejecuta y desinstala el producto |

© 2026 Castro Labs. Todos los derechos reservados.
