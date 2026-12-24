# Arquitectura técnica

## Principio rector: solo manos finalizadas

La entrada son **archivos**: historiales de texto de manos terminadas, imágenes, videos o un
escenario escrito a mano. No existe código de captura de pantalla, de enumeración de ventanas
ajenas, de lectura de memoria de otros procesos ni de generación de clics o pulsaciones. La capa
transparente solo se ancla al reproductor propio de la aplicación y se oculta con él. No es un
ajuste que se pueda activar: es la ausencia de esa funcionalidad. `tests/test_scope.py` falla si
alguien introduce en el código las API correspondientes.

## Flujo

```
historial .txt ─► core.history ─┐
imagen / video ─► vision ───────┼─► TableState ─► analysis ─► AnalysisView ─► ui.overlay
editor manual ─────────────────┘        │            │
                                        │            ├─ stats.equity   (exacto o Monte Carlo)
                    corrección manual ◄─┘            ├─ strategy.villains (rangos rivales)
                    si falta un dato crítico         ├─ strategy.engine   (EV por acción)
                                                     └─ strategy.explain  (texto)
```

| Paquete | Responsabilidad | Depende de |
|---|---|---|
| `core` | Cartas, evaluador, reglas, botes, historiales | NumPy |
| `stats` | Rangos, equity, incertidumbre, pot odds, EV, outs | `core` |
| `strategy` | Rangos rivales, preflop, EV de cada acción, explicaciones | `stats` |
| `vision` | Cartas, OCR, asientos, video, calibración | OpenCV, tesserocr (carga diferida) |
| `ui` | Reproductor, capa, bandeja, ajustes, editor | PySide6 |

`core`, `stats` y `strategy` no conocen Qt ni OpenCV y se prueban sin interfaz.

## Decisiones sobre dependencias (verificadas en diciembre de 2026)

| Candidato | Licencia | Estado en PyPI | Decisión |
|---|---|---|---|
| OpenCV 5.1 (`opencv-python-headless`) | Apache-2.0; FFmpeg LGPL-2.1 | nov. 2026, wheel Windows x64 | **Sí.** Imagen y decodificación de video. Variante *headless* para no duplicar Qt. |
| Tesseract 5.5 (vía `tesserocr` 2.13) | Apache-2.0 / MIT | nov. 2026, wheel con las DLL incluidas | **Sí.** OCR de importes en proceso; el usuario no instala nada. |
| PySide6-Essentials 6.12 | LGPL-3.0 | dic. 2026 | **Sí.** Capa translúcida, DPI por monitor, bandeja. Enlazado dinámico. |
| NumPy 2.5 | BSD-3 | nov. 2026 | **Sí.** Ya lo exige OpenCV; soporta todo el cálculo. |
| Treys 0.1.8 | MIT | sin cambios desde 2022 | **Solo pruebas.** Evaluador escalar en Python puro. El enlace del encargo es un *fork*; el original es `ihendley/treys`. |
| Eval7 0.1.11 | MIT | jul. 2026, wheels hasta Python 3.12 | **No.** Sin wheel para el Python usado (3.13) y redundante con el evaluador propio. |
| PokerKit 0.7.9 | MIT | dic. 2026 | **Solo pruebas.** Oráculo independiente de reglas y botes secundarios. El producto necesita estados parciales con datos desconocidos, que PokerKit no modela. |
| llama.cpp | MIT | activo | **Opcional, no incluido.** Ver «IA local». |

### ¿C++, Rust o Cython?

No. El evaluador vectorizado mide ~105 millones de manos/s por núcleo en la máquina de desarrollo.
Un escenario de 9 jugadores en modo «preciso» tarda ~0,35 s. El perfil no justifica otro lenguaje.

## Evaluador

Cada carta aporta una clave de 32 bits cuya suma identifica de forma única los siete rangos y el
posible color; una tabla de 7,8 M entradas `uint16` (15,6 MB) da el rango. La tabla se genera al
primer uso (~0,25 s) desde un evaluador general de bits, verificado contra las frecuencias
combinatorias exactas de las 2 598 960 manos de 5 cartas y contra Treys.

## Monte Carlo

* **Exacto primero.** Si mesas × asignaciones × jugadores cabe en el presupuesto, se enumera.
* **Muestreo conjunto sin sesgo.** Ante una colisión de cartas se rechaza la muestra completa;
  volver a sortear solo a un jugador sesgaría rangos solapados. Los rangos uniformes se reparten
  directamente del mazo restante.
* **Parada adaptativa** por error estándar, tiempo o número de muestras. El modo automático mide
  primero la velocidad del equipo.
* **Reproducible con semilla**, independientemente del número de hilos.
* Lotes de 16 384 muestras: memoria acotada y cancelación en milisegundos.
* Máximo `min(4, núcleos − 1)` hilos, creados por cálculo; en reposo no queda ninguno.

## Lectura de cartas

Rango y palo se comparan con plantillas de 32×32 y el color limita los palos posibles. ♠ y ♣ se
separan por forma (anchura de la punta, huecos entre lóbulos y cuello). Con evidencia débil o
contradictoria la carta queda como ilegible.

## Estrategia: qué es verificado y qué no

| Etiqueta | Cuándo | Garantía |
|---|---|---|
| Solución verificada | Preflop, todos retirados hasta la ciega pequeña, ≤ 20 BB efectivas: push/fold contra la ciega grande, sin rake ni ante | Equilibrio **de ese juego reducido** (solo all-in o fold), explotabilidad medida < 10⁻⁶ BB. No es GTO del juego completo. |
| Aproximación | Postflop y resto de decisiones con EV | EV a una decisión vista, con rango rival y frecuencia de retirada supuestos. |
| Regla heurística | Aperturas preflop | Porcentajes de apertura por posición, no resueltos. |

## IA local

Las explicaciones se generan con **plantillas deterministas**. Un modelo de 1–3 GB más su contexto
compromete el objetivo de 8 GB de RAM y no añade información. Como componente opcional, el usuario
puede indicar un ejecutable `llama-cli` y un modelo GGUF propios: se lanza bajo demanda, termina al
responder (libera su memoria) y su texto se descarta si contiene cualquier número que no figure en
los datos calculados.

## Privacidad

Las manos viven solo en memoria. En disco solo se guardan `settings.json` y, si el usuario enseña
cartas a la aplicación, plantillas de 32×32 píxeles de símbolos sueltos.
