# Informe de pruebas y limitaciones

Versión 1.0.0 · 24 de diciembre de 2026. Las cifras de Windows proceden de la
[ejecución 51603639738](https://github.com/castrolabia-code/kb-poker-mind/actions/runs/51603639738)
de GitHub Actions; las marcadas «desarrollo», de un Linux con 4 CPU.

## Lo que no se ha podido probar

Léelo antes que los resultados.

1. **Capturas o videos reales de GGPoker.** No se disponía de ninguno. La visión se ha medido con
   mesas y cartas **sintéticas**. Hay que esperar más datos ilegibles y tener que calibrar.
2. **Historiales reales exportados de GGPoker.** Los de las pruebas están escritos a mano con ese
   formato. Una variante no prevista se rechaza con un aviso.
3. **Windows 10 y 11 de escritorio.** Se ha probado en Windows Server 2022 y 2025, que comparten
   base con ellos, pero no son lo mismo.
4. **Un equipo físico de 8 GB.** Las máquinas de prueba tienen 16 GB y 4 CPU. La memoria usada
   (abajo) deja margen, pero el objetivo de rendimiento en 8 GB **no está demostrado**.
5. **Varios monitores con escalas distintas** y pantalla táctil.
6. **La IA local con un modelo real.** Solo se ha probado el filtro que descarta textos con cifras
   o acciones ajenas al cálculo.
7. **Calidad estratégica frente a un solver.** Salvo push/fold, las recomendaciones no se han
   contrastado con una solución de referencia.

## Pruebas automáticas

189 pruebas, todas superadas en Windows Server 2025 (34,7 s).

| Área | Qué se comprueba |
|---|---|
| Evaluador | Frecuencias exactas de las 2 598 960 manos de 5 cartas, 7462 clases, 4000 manos contra Treys, empates |
| Reglas | Acciones legales, apuestas y botes secundarios contra PokerKit, 2 a 9 jugadores |
| Datos | Cartas duplicadas, información incompleta, manos sin terminar (se rechazan) |
| Equity | Exacta contra Monte Carlo, intervalos, semillas, colisiones entre rangos, cancelación, memoria acotada |
| Matemáticas | Pot odds, EV, rake, outs, SPR, rangos |
| Estrategia | Clasificación preflop, push/fold, no mirar cartas ocultas, nunca acciones ilegales |
| Robustez | 200 manos aleatorias completas: fichas conservadas, sin excepciones |
| Visión | Tipografías no vistas, OCR, lecturas erróneas, ruido, mesas desplazadas y escaladas |
| Interfaz | Capa, atajos, arrastre, preferencias, escalas 100, 125, 150 y 200 % |
| Alcance | Ausencia de captura de pantalla, control de otras ventanas, clics y red |

### Instalador (Windows Server 2022 y 2025)

Todo superado en ambos: instalación silenciosa sin administrador, accesos directos, registro en
Aplicaciones, licencias, autocomprobación a cuatro escalas (historial, capa, visión y OCR), arranque
normal, reinstalación y desinstalación sin restos de carpeta, menú, escritorio ni registro.

| Medida | Server 2022 | Server 2025 |
|---|---|---|
| Instalador / instalado | 74,1 MB / 283 MB | 74,1 MB / 283 MB |
| Memoria tras arrancar | 81,5 MB | 88,2 MB |
| Memoria con visión y OCR cargados | 143–173 MB | 150–186 MB |
| CPU en reposo | 0 % | 0 % |
| Ventana lista | 0,26–0,55 s | 0,31–0,65 s |
| Primer análisis, contado desde el arranque | 0,7 s | 0,8–1,4 s |
| Ídem, **primera ejecución tras instalar** | 6,0 s | 5,7 s |

La demora solo se observó en la primera ejecución. La causa no se ha analizado.

### Tiempo de cálculo (Windows Server 2025, 4 CPU)

| Situación | Rápido | Equilibrado | Preciso | Automático |
|---|---|---|---|---|
| 2 jugadores, preflop | 281 ms * | 14 ms | 89 ms | 16 ms |
| 6 jugadores, preflop | 13 ms | 31 ms | 188 ms | 35 ms |
| 9 jugadores, preflop | 19 ms | 37 ms | 227 ms | 53 ms |
| 2 jugadores, flop (exacto) | 8 ms | 8 ms | 7 ms | 10 ms |
| 3 jugadores, flop | 10 ms | 21 ms | 76 ms | 21 ms |
| Margen de error máximo (95 %) | ±0,41 | ±0,25 | ±0,10 | ±0,25 |

\* Es el primer cálculo e incluye generar las tablas. Márgenes en puntos porcentuales.

### Lectura de cartas sintéticas

6552 cartas (desarrollo) con ocho tipografías de rango y siete de palo, tres estilos, ruido y
desenfoque: **0 erróneas**, 75 declaradas ilegibles (98,9 % leídas; 98,2 % con cartas de 40 px de
alto). Sus archivos no intervienen en las plantillas, pero Liberation Sans es casi igual a
Arimo, que sí está, y las de palo ayudaron a ajustar el separador de ♠ y ♣ y no son del todo independientes. La validación independiente son Arial, Segoe UI,
Verdana, Tahoma y Segoe UI Symbol en Windows: 0 erróneas y como mucho un 5 % de ilegibles.

## Fallos encontrados y corregidos

| Fallo | Cómo apareció |
|---|---|
| Hasta un 17 % de cartas ilegibles por confundir ♠ y ♣ | Primera ejecución en Windows, con sus tipografías |
| Frecuencia de retirada calculada con todo el stack propio, no con lo que el rival puede perder: recomendaba faroles sin equity contra stacks cortos | Manos aleatorias |
| Exceso de FOLD en la ciega pequeña y en el botón mano a mano | Manos aleatorias |
| Resubir era legal aunque ningún rival pudiera cubrirlo | Comparación con PokerKit |
| La prueba de cancelación dependía de la velocidad del equipo y falló una vez en Ubuntu | Esa misma ejecución de Actions; ahora es determinista |
| La prueba de escalado usaba en Windows un modo de Qt sin tipografías | Primera ejecución en Windows |

## Limitaciones del producto

- **No es GTO.** Solo es una solución verificada el push/fold de ciega contra ciega hasta 20 BB, sin
  rake ni ante, y solo de ese juego reducido.
- **El EV mira una sola decisión.** No modela resubidas ni calles futuras; supone que los rivales se
  retiran con la frecuencia que hace indiferente un farol. Puede favorecer apuestas grandes. Se
  frena con reglas marcadas como `HEURÍSTICA`.
- **Los rangos rivales son supuestos** según posición y acciones. Si conoces algo mejor, escríbelo.
- El porcentaje de un rival con cartas ocultas (≈) hereda ese supuesto; su margen de error solo
  mide el muestreo.
- Si un historial reparte la mesa más de una vez, se usa solo la primera.
- El instalador **no está firmado**: SmartScreen puede avisar. Evitarlo exige un certificado.

## Repetir las pruebas

```bash
python -m pytest -n auto
```

```bash
python tools/benchmark.py
```
