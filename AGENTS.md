# Guía para agentes y colaboradores

## Reglas que no se negocian

1. **Solo manos finalizadas.** Nada de captura de pantalla, lectura de otras ventanas o procesos,
   clics, pulsaciones, red ni evasión de controles. `tests/test_scope.py` lo vigila: no se relaja.
2. **Nunca inventar datos.** Lo no reconocido es `None`, y lo crítico detiene el cálculo
   (`AnalysisBlocked`).
3. **No mirar cartas ocultas.** El rango de un rival depende solo de acciones públicas.
4. **Honestidad estratégica.** Toda recomendación lleva `Basis`, supuestos y confianza. No usar «GTO»
   salvo para la solución push/fold verificada, y con su alcance.
5. **La IA no calcula.** Solo redacta, y su texto se valida.
6. **No guardar manos.** En disco solo van preferencias y símbolos aprendidos.
7. Funciones excluidas por el propietario: historial permanente, academia, bankroll, contabilidad,
   seguimiento de resultados, bots e integración con cuentas.

## Convenciones

- Código y textos en español; identificadores en inglés.
- `core`, `stats` y `strategy` no importan Qt ni OpenCV.
- OpenCV y tesserocr se importan de forma diferida: el arranque con historiales no debe cargarlos.
- Los parámetros no demostrados se marcan con `HEURÍSTICA` en un comentario.
- Asientos numerados desde 1; `slot` 0 es siempre el usuario (abajo en pantalla).
- `Player.bet` es lo apostado en la calle; `committed`, en toda la mano; `TableState.pot` incluye las
  apuestas en curso.

## Antes de confirmar un cambio

```bash
ruff check src tests tools
```

```bash
python -m pytest -n auto
```

En pruebas de interfaz usa `tests/uihelp.pump`, no `QTest.qWait` (retiene el GIL y bloquea los hilos).
Las cifras de `docs/INFORME_PRUEBAS.md` deben salir de una ejecución real.
