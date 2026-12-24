# KB POKER MIND — Manual de uso

Análisis de manos **finalizadas** de Texas Hold'em No Limit (cash). La aplicación trabaja con
archivos que tú abres. No lee la pantalla ni otras ventanas, y no sirve para partidas en curso.

## Instalar

Ejecuta `KB-POKER-MIND-Setup-x64.exe`. No pide permisos de administrador ni necesita nada más.
El instalador no está firmado digitalmente: Windows SmartScreen puede avisar. En ese caso pulsa
«Más información» y «Ejecutar de todas formas» si el archivo procede de la fuente oficial.

## Tres formas de empezar

1. **Historial de manos (recomendado).** Exporta tus manos desde GGPoker como texto y abre el
   archivo `.txt`. No interviene ningún reconocimiento visual, así que los datos son exactos.
2. **Imagen o video.** Abre una captura o grabación de una mano terminada (PNG, JPG, BMP, WEBP,
   MP4, MKV, AVI, MOV, WEBM).
3. **Escenario.** Pulsa «Escenario» y escribe tus cartas, la mesa, las fichas y las apuestas.

También puedes arrastrar el archivo a la ventana.

## Leer la capa

- **Porcentaje sobre cada jugador:** probabilidad de ganar la mano en solitario.
- **≈ delante del número:** las cartas de ese rival están ocultas. Es una estimación basada en un
  rango supuesto, no un dato.
- **Colores:** verde intenso 80–100, verde claro 60–79, amarillo 40–59, naranja 20–39, rojo 0–19.
  Solo indican probabilidad. Un porcentaje rojo puede ser un CALL correcto si el precio es bueno.
- **Recuadro lila:** la acción sugerida. Aparece solo cuando te toca decidir a ti.

## Atajos (se cambian en Configuración)

| Tecla | Acción |
|---|---|
| → / ← | Paso siguiente / anterior (en video, siguiente / anterior cambio) |
| Ctrl+→ / Ctrl+← | Mano siguiente / anterior |
| Espacio | Mostrar u ocultar la capa |
| M | Minimalista → explicativo → avanzado |
| E | Corregir datos o fijar el rango de un rival |
| P | Mover etiquetas (repite para terminar) |
| Ctrl+P | Pausar el análisis |
| Ctrl+O / Ctrl+N / Ctrl+, | Abrir / nuevo escenario / configuración |

Al cerrar la ventana, la aplicación queda en la bandeja del sistema. Para terminar, usa «Salir».

## Imágenes y video: calibrar

La aplicación localiza la mesa sola si hay al menos tres cartas comunitarias visibles. Si algo no
encaja, pulsa **Calibrar**:

- Arrastra un asiento o la fila de cartas comunitarias. Con Mayús mueves una sola zona.
- La esquina inferior derecha de cada zona cambia su tamaño.
- «Guardar zonas» conserva la calibración para ese número de jugadores.

En Configuración → Imágenes indica el número de asientos y, si los importes no están en BB, las
ciegas.

Lo que no se reconoce con seguridad **no se inventa**: si falta una carta tuya o de la mesa, el
cálculo se detiene y te pide corregirla. Al corregir una carta, la aplicación aprende ese dibujo.

## Rangos de los rivales

En «Corregir» puedes escribir el rango de cada rival: `22+, ATs+, KQo`, `T9s-T6s`, `AK:0.5` (peso)
o `15%`. Si lo dejas vacío se estima por posición y acciones; el modo avanzado muestra cuál se usó.

## Tipos de recomendación

- **Solución verificada:** ciega pequeña contra ciega grande con 20 BB o menos, en el juego reducido
  a all-in o retirarse, sin rake.
- **Aproximación:** valor esperado calculado con rangos supuestos.
- **Regla heurística:** aperturas orientativas por posición.

Ninguna es una solución GTO de la mesa completa.

## IA local (opcional)

Las explicaciones no la necesitan. Si tienes `llama-cli` de llama.cpp y un modelo GGUF, puedes
indicarlos en Configuración → IA local. Solo reescribe la frase; nunca calcula.

## Privacidad

Las manos no se guardan. Solo se conservan tus preferencias en
`%APPDATA%\Castro Labs\KB POKER MIND`. La aplicación no usa la red.
