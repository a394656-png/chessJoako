# Chess Studio

Base de datos + tablero de análisis para estudiar tus partidas, al estilo ChessBase.
Versión 2: interfaz reescrita en **PySide6 (Qt)**; la lógica de ajedrez sigue en `chess_core.py`.

## Cómo correrlo

```
cd Downloads\ChessProject
uv run main.py
```

`uv` lee `pyproject.toml` e instala solo PySide6 y python-chess la primera vez.
(Sin uv: `pip install PySide6 chess` y luego `python main.py`.)

Stockfish: la app lo busca sola en la ruta que ya tenías guardada; si no lo encuentra,
elígelo en **Archivo > Configuración**. En esa misma ventana pon **tus usuarios**
(ej. `Lichocholeyva`) para que la app sepa cuáles partidas son tuyas (marcador, color, tablero girado).

Tus datos no se movieron: siguen en `~/ChessApp/partidas` y `~/ChessApp/estudios`, y son PGN normales.

## Qué hay

**Biblioteca** (pestaña fija)
- Árbol a la izquierda: Partidas, Estudios (Libro › Capítulo, con las subcarpetas que quieras) y los repertorios de blancas/negras. Clic derecho para crear, renombrar o eliminar.
- Lista de partidas ordenable por cualquier columna, con buscador (Ctrl+F), tu marcador y precisión media de lo que estés viendo.
- Vista previa a la derecha (rueda del ratón o flechas para pasar jugadas). Doble clic o Enter abre la partida.
- Clic derecho en partidas: mover a carpeta, título, repertorio, calcular precisión en bloque, eliminar (va a la papelera).
- Descargar de lichess / chess.com e importar archivos PGN con muchas partidas.

**Tablero** (una pestaña por partida, puedes tener varias abiertas)
- Mover con clic o arrastrando; promoción con menú; rueda del ratón para navegar.
- Flechas y marcas con clic derecho: verde (normal), rojo (Ctrl), amarillo (Shift), azul (Alt). Se guardan en el PGN.
- Notación con variantes, comentarios y figuras. Clic derecho en una jugada: `!` `?` `!!` `??`, subir variante, borrar desde ahí.
- El comentario de la jugada se escribe abajo de la notación y se guarda solo.
- Motor en vivo (tecla **E**): varias líneas, barra de evaluación, flechas de las mejores jugadas; clic en una línea la juega.
- Explorador: qué se jugó en **tus partidas**, en Lichess o en Maestros desde la posición actual.
- Revisión completa (Ctrl+R): clasifica cada jugada, calcula precisión y dibuja la gráfica. Las evaluaciones se guardan en el PGN, así que al reabrir no hay que repetirla.
- Posición personalizada (menú Partida): editor de posición o pegar un FEN.

## Explorador de Maestros / Lichess (token)

Desde 2025 lichess pide un token para usar su explorador de aperturas (es gratis):

1. Entra a lichess.org con tu cuenta.
2. Abre https://lichess.org/account/oauth/token/create
3. Ponle un nombre (ej. "Chess Studio"), **no marques ningun permiso**, y dale *Create*.
4. Copia el token (empieza con `lip_`).
5. En la app: Archivo > Configuracion > **Token de lichess**, pegalo y Guardar.

Luego, en una partida: panel de abajo a la derecha > pestana **Explorador** > elige **Maestros**.
La app recuerda la fuente que elegiste.

## Atajos

| Tecla | Acción |
|---|---|
| ← → | jugada anterior / siguiente |
| ↑ ↓ | cambiar de variante |
| Home / End | inicio / final |
| E | motor sí/no |
| F | girar tablero |
| Ctrl+R | revisión completa |
| Ctrl+S | guardar |
| Ctrl+N | partida nueva |
| Ctrl+O | abrir un PGN cualquiera |
| Ctrl+Shift+V | pegar PGN del portapapeles |
| Ctrl+Shift+C | copiar PGN |
| Ctrl+1 | ir a la biblioteca |
| Ctrl+W | cerrar pestaña |

## Archivos

```
main.py                  arranque
chess_core.py            lógica sin interfaz: árbol de jugadas, PGN, biblioteca, descargas, precisión
openings_data.json       libro de aperturas (3,865 posiciones, de lichess, CC0)
build_openings_book.py   regenera el libro de aperturas
ui/theme.py              colores, temas de tablero y estilos  <- aquí se cambia el aspecto
ui/board.py              tablero y barra de evaluación
ui/panels.py             notación, motor, explorador, gráfica
ui/game_tab.py           una pestaña de partida
ui/library.py            la biblioteca
ui/dialogs.py            ventanas emergentes
ui/engine.py             hilos: motor en vivo y tareas de fondo
ui/main_window.py        ventana principal, menús, descargas
```

## Cambios respecto a la versión anterior (CustomTkinter)

- La clasificación de jugadas usa la caída de probabilidad de victoria (como lichess), no centipeones crudos.
- Guardar ya no borra datos del PGN original (Elo, ritmo, evento…).
- Las partidas nuevas se guardan como archivo dentro de la carpeta seleccionada (antes: una carpeta por partida). Las carpetas viejas se siguen leyendo igual.
- Eliminar manda a la papelera en vez de borrar definitivamente.
- La parte de ligas/comunidad quedó fuera de esta versión, como acordamos.

## Probado y no probado

Probado aquí sin pantalla (Linux): abrir/guardar, variantes, flechas, revisión, biblioteca, mover/eliminar, editor de posición.
**No** se pudo probar aquí: Stockfish real (se usó un motor simulado), las descargas de lichess/chess.com y el explorador en línea, ni la app corriendo en Windows.
