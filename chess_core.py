"""
chess_core.py - Logica de ajedrez reutilizable (SIN interfaz grafica).

Aqui vive todo lo que no depende de Qt: el arbol de jugadas con
variantes, leer/escribir PGN, la biblioteca de partidas en disco
(carpetas, indice de headers), descargas de chess.com/lichess, el libro
de aperturas y las formulas de precision. La interfaz (carpeta ui/)
solo importa de aqui.
"""

import os
import re
import io
import json
import math
import shutil
import datetime
import urllib.request
import urllib.error
import urllib.parse

import chess
import chess.pgn
import chess.engine
import chess.polyglot

# ---------------------------------------------------------------------------
# Carpetas y configuracion
# ---------------------------------------------------------------------------

APP_DIR = os.path.join(os.path.expanduser("~"), "ChessApp")
GAMES_DIR = os.path.join(APP_DIR, "partidas")      # partidas sueltas / descargadas
STUDIES_DIR = os.path.join(APP_DIR, "estudios")    # Libro -> Capitulo -> analisis
CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".chess_app_config.json")
INDEX_PATH = os.path.join(APP_DIR, ".indice.json")

DEFAULT_CONFIG = {
    "stockfish_path": "",
    "engine_multipv": 3,
    "engine_threads": 2,
    "engine_hash": 128,
    "review_time": 0.4,        # segundos por jugada en "Revision completa"
    "board_theme": "Azul",
    "figurines": True,          # notacion con figuritas en vez de letras
    "my_usernames": "",         # tus usuarios separados por coma (para estadisticas)
    "lichess_token": "",        # opcional, para el explorador de aperturas
}


def ensure_dirs():
    for d in (GAMES_DIR, STUDIES_DIR):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass


def load_config():
    config = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            config.update(json.load(f))
    except (OSError, ValueError):
        pass
    return config


def save_config(config):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)
    except OSError:
        pass


def find_stockfish(config):
    """Devuelve una ruta valida a Stockfish o '' si no se encuentra.
    Primero la configurada; si ya no existe, busca en el PATH."""
    path = config.get("stockfish_path", "")
    if path and os.path.isfile(path):
        return path
    found = shutil.which("stockfish") or shutil.which("stockfish.exe")
    return found or ""


def my_usernames(config):
    return {u.strip().lower() for u in config.get("my_usernames", "").split(",") if u.strip()}


# ---------------------------------------------------------------------------
# Evaluacion, clasificacion de jugadas y precision
# ---------------------------------------------------------------------------

MATE_SCORE = 100000


def format_eval_cp(cp):
    """Centipeones (blancas positivo) -> texto: '+0.35', '-1.20', '#3', '#-2'."""
    if cp is None:
        return "?"
    if abs(cp) >= MATE_SCORE - 1000:
        moves = MATE_SCORE - abs(cp)
        return f"#{moves}" if cp > 0 else f"#-{moves}"
    return f"{cp / 100:+.2f}"


def cp_to_win_percent(cp):
    """% de probabilidad de victoria de blancas (0-100), formula de lichess."""
    if cp is None:
        return 50.0
    cp = max(-2000, min(2000, cp))
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def move_accuracy_percent(win_before, win_after):
    """Ambos % medidos desde el punto de vista de quien jugo."""
    drop = max(0.0, win_before - win_after)
    accuracy = 103.1668 * math.exp(-0.04354 * drop) - 3.1669
    return max(0.0, min(100.0, accuracy))


# (etiqueta, simbolo, clave de color). La clasificacion usa la CAIDA de
# probabilidad de victoria (no centipeones crudos): perder 150cp con +9
# no cambia nada, perder 150cp en una posicion igualada es un error.
def classify_drop(win_drop):
    if win_drop <= 1.0:
        return "Mejor jugada", "", "best"
    if win_drop <= 5.0:
        return "Buena", "", "good"
    if win_drop <= 10.0:
        return "Imprecision", "?!", "inaccuracy"
    if win_drop <= 20.0:
        return "Error", "?", "mistake"
    return "Error grave", "??", "blunder"


def review_from_evals(eval_before, eval_after, white_moved):
    """Arma el dict de revision de UNA jugada a partir de las dos
    evaluaciones (centipeones, punto de vista de blancas)."""
    wb, wa = cp_to_win_percent(eval_before), cp_to_win_percent(eval_after)
    if not white_moved:
        wb, wa = 100 - wb, 100 - wa
    label, symbol, key = classify_drop(wb - wa)
    return {
        "eval_before": eval_before, "eval_after": eval_after,
        "label": label, "symbol": symbol, "key": key,
        "accuracy": move_accuracy_percent(wb, wa),
    }


def analyze_mainline(engine, root, think_time=0.3, progress_cb=None, should_stop=None):
    """Revisa la linea principal de un arbol MoveNode con un motor ya
    abierto. Guarda el resultado en node.review de cada jugada y
    devuelve (precision_blancas, precision_negras, lista_de_evals)."""
    nodes = mainline_nodes(root)
    if not nodes:
        return None, None, []
    board = board_at_node(root)
    limit = chess.engine.Limit(time=think_time)

    def evaluate(b, fallback):
        if b.is_checkmate():
            return -MATE_SCORE if b.turn == chess.WHITE else MATE_SCORE
        try:
            info = engine.analyse(b, limit)
            return info["score"].white().score(mate_score=MATE_SCORE)
        except Exception:
            return fallback

    evals = [evaluate(board, 0)]
    for i, node in enumerate(nodes):
        if should_stop and should_stop():
            return None, None, []
        board.push(node.move)
        evals.append(evaluate(board, evals[-1]))
        if progress_cb:
            progress_cb(i + 1, len(nodes))

    accs = {True: [], False: []}
    board = board_at_node(root)
    for i, node in enumerate(nodes):
        white_moved = board.turn == chess.WHITE
        node.review = review_from_evals(evals[i], evals[i + 1], white_moved)
        node.eval_cp = evals[i + 1]
        accs[white_moved].append(node.review["accuracy"])
        board.push(node.move)

    root.eval_cp = evals[0]

    def avg(values):
        return sum(values) / len(values) if values else None
    return avg(accs[True]), avg(accs[False]), evals


def restore_reviews(root):
    """Al abrir un PGN que ya trae evaluaciones ([%eval], nuestras o de
    lichess), reconstruye la revision sin volver a correr el motor."""
    board = board_at_node(root)
    before = root.eval_cp if root.eval_cp is not None else 20
    for node in mainline_nodes(root):
        white_moved = board.turn == chess.WHITE
        board.push(node.move)
        after = node.eval_cp
        if board.is_checkmate():
            after = MATE_SCORE if white_moved else -MATE_SCORE
        if after is None:
            break
        node.review = review_from_evals(before, after, white_moved)
        before = after


def classify_time_control(tc):
    """'180+2' -> 'Blitz 3+2' (mismas categorias que lichess)."""
    if not tc or tc == "?":
        return ""
    if tc == "-":
        return "Correspondencia"
    parts = tc.split("+")
    try:
        base = int(parts[0].split("/")[-1])
        inc = int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        return ""
    estimate = base + 40 * inc
    if estimate < 30:
        cat = "UltraBala"
    elif estimate < 180:
        cat = "Bala"
    elif estimate < 480:
        cat = "Blitz"
    elif estimate < 1500:
        cat = "Rapida"
    else:
        cat = "Clasica"
    base_txt = f"{base // 60}" if base >= 60 else f"{base}s"
    return f"{cat} {base_txt}+{inc}"


# ---------------------------------------------------------------------------
# Arbol de jugadas
# ---------------------------------------------------------------------------

class MoveNode:
    """Un nodo = una jugada. La raiz no tiene jugada: es la posicion
    inicial (self.fen guarda su FEN si la partida no empieza desde la
    posicion normal)."""

    def __init__(self, move=None, san=None, parent=None):
        self.move = move
        self.san = san
        self.parent = parent
        self.children = []      # children[0] = linea principal, el resto variantes
        self.comment = ""
        self.nag = ""           # "!", "?", "!!", "??", "!?", "?!"
        self.marks = []         # [(casilla, color)]
        self.arrows = []        # [(desde, hasta, color)]
        self.review = None      # dict de review_from_evals, o None
        self.eval_cp = None     # evaluacion del motor DESPUES de esta jugada (se guarda en el PGN)
        self.fen = None         # solo en la raiz

    def add_child(self, move, san):
        child = MoveNode(move, san, self)
        self.children.append(child)
        return child

    def find_child(self, move):
        for child in self.children:
            if child.move == move:
                return child
        return None

    def root(self):
        node = self
        while node.parent is not None:
            node = node.parent
        return node

    def is_mainline(self):
        node = self
        while node.parent is not None:
            if node.parent.children[0] is not node:
                return False
            node = node.parent
        return True

    def ply(self):
        n, node = 0, self
        while node.parent is not None:
            n += 1
            node = node.parent
        return n


def board_at_node(node):
    """Reconstruye el tablero jugando desde la raiz hasta node."""
    moves = []
    cur = node
    while cur.parent is not None:
        moves.append(cur.move)
        cur = cur.parent
    board = chess.Board(cur.fen) if cur.fen else chess.Board()
    for mv in reversed(moves):
        board.push(mv)
    return board


def mainline_nodes(root):
    nodes, node = [], root
    while node.children:
        node = node.children[0]
        nodes.append(node)
    return nodes


def promote_variation(node):
    """Sube la variante de node un nivel (la vuelve principal en su
    punto de bifurcacion mas cercano). Devuelve True si cambio algo."""
    cur = node
    while cur.parent is not None:
        siblings = cur.parent.children
        if siblings[0] is not cur:
            siblings.remove(cur)
            siblings.insert(0, cur)
            return True
        cur = cur.parent
    return False


def delete_node(node):
    """Borra node y todo lo que cuelga de el. Devuelve el padre."""
    parent = node.parent
    if parent is not None:
        parent.children.remove(node)
    return parent


# ---------------------------------------------------------------------------
# PGN <-> arbol (con flechas/marcas en formato estandar [%csl]/[%cal])
# ---------------------------------------------------------------------------

COLOR_CODES = {"green": "G", "red": "R", "yellow": "Y", "blue": "B"}
CODE_COLORS = {v: k for k, v in COLOR_CODES.items()}
NAG_SYMBOLS = {1: "!", 2: "?", 3: "!!", 4: "??", 5: "!?", 6: "?!"}
SYMBOL_NAGS = {v: k for k, v in NAG_SYMBOLS.items()}


def encode_annotations(comment_text, marks, arrows):
    parts = []
    if marks:
        parts.append("[%csl " + ",".join(
            f"{COLOR_CODES.get(c, 'G')}{chess.square_name(sq)}" for sq, c in marks) + "]")
    if arrows:
        parts.append("[%cal " + ",".join(
            f"{COLOR_CODES.get(c, 'G')}{chess.square_name(a)}{chess.square_name(b)}"
            for a, b, c in arrows) + "]")
    tags = "".join(parts)
    return (tags + " " + comment_text).strip() if comment_text else tags


def strip_clock_and_eval_tags(text):
    """Quita [%clk ...], [%eval ...], [%emt ...] que meten chess.com/lichess."""
    cleaned = re.sub(r"\[%(clk|eval|emt|timestamp)[^\]]*\]", "", text)
    return re.sub(r"\{\s*\}", "", cleaned)


def decode_annotations(comment):
    """Comentario PGN -> (texto, marks, arrows)."""
    if not comment:
        return "", [], []
    text = strip_clock_and_eval_tags(comment)
    marks, arrows = [], []
    for match in re.finditer(r"\[%csl ([^\]]*)\]", text):
        for token in match.group(1).split(","):
            token = token.strip()
            try:
                marks.append((chess.parse_square(token[1:3]), CODE_COLORS.get(token[0], "green")))
            except (ValueError, IndexError):
                pass
    for match in re.finditer(r"\[%cal ([^\]]*)\]", text):
        for token in match.group(1).split(","):
            token = token.strip()
            try:
                arrows.append((chess.parse_square(token[1:3]), chess.parse_square(token[3:5]),
                               CODE_COLORS.get(token[0], "green")))
            except (ValueError, IndexError):
                pass
    text = re.sub(r"\[%c[sa]l [^\]]*\]", "", text)
    return text.strip(), marks, arrows


def _eval_of(pgn_node):
    try:
        score = pgn_node.eval()
    except Exception:
        return None
    return score.white().score(mate_score=MATE_SCORE) if score is not None else None


def _to_engine_score(cp):
    if abs(cp) >= MATE_SCORE - 1000:
        moves = MATE_SCORE - abs(cp)
        if moves == 0:
            return None
        return chess.engine.PovScore(chess.engine.Mate(moves if cp > 0 else -moves), chess.WHITE)
    return chess.engine.PovScore(chess.engine.Cp(int(cp)), chess.WHITE)


def tree_from_pgn(pgn_game):
    """chess.pgn.Game -> (raiz MoveNode, dict de headers)."""
    root = MoveNode()
    root.eval_cp = _eval_of(pgn_game)
    start = pgn_game.board()
    if start.fen() != chess.STARTING_FEN:
        root.fen = start.fen()
    root.comment, root.marks, root.arrows = decode_annotations(pgn_game.comment or "")

    # iterativo (no recursivo) para aguantar partidas muy largas
    stack = [(pgn_game, root)]
    while stack:
        pgn_node, tree_node = stack.pop()
        for variation in pgn_node.variations:
            child = tree_node.add_child(variation.move, variation.san())
            child.comment, child.marks, child.arrows = decode_annotations(variation.comment or "")
            child.eval_cp = _eval_of(variation)
            for nag in variation.nags:
                if nag in NAG_SYMBOLS:
                    child.nag = NAG_SYMBOLS[nag]
            stack.append((variation, child))
    restore_reviews(root)
    return root, dict(pgn_game.headers)


def tree_to_pgn(root, headers):
    """Arbol + headers -> chess.pgn.Game listo para str(game)."""
    game = chess.pgn.Game()
    game.headers.clear()
    base = {"Event": "Analisis", "Site": "?", "Date": "????.??.??", "Round": "?",
            "White": "?", "Black": "?", "Result": "*"}
    base.update({k: v for k, v in headers.items() if v not in (None, "")})
    for key, value in base.items():
        game.headers[key] = str(value)
    if root.fen:
        game.setup(chess.Board(root.fen))
    game.comment = encode_annotations(root.comment, root.marks, root.arrows)

    stack = [(game, root)]
    while stack:
        pgn_node, tree_node = stack.pop()
        for i, child in enumerate(tree_node.children):
            new = pgn_node.add_main_variation(child.move) if i == 0 else pgn_node.add_variation(child.move)
            new.comment = encode_annotations(child.comment, child.marks, child.arrows)
            if child.nag in SYMBOL_NAGS:
                new.nags.add(SYMBOL_NAGS[child.nag])
            score = _to_engine_score(child.eval_cp) if child.eval_cp is not None else None
            if score is not None:
                new.set_eval(score)
            stack.append((new, child))
    return game


def read_game_file(path):
    """Lee la primera partida de un .pgn. Devuelve (raiz, headers) o None."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            game = chess.pgn.read_game(f)
    except OSError:
        return None
    if game is None:
        return None
    return tree_from_pgn(game)


def write_game_file(path, root, headers):
    game = tree_to_pgn(root, headers)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(str(game) + "\n")
    os.replace(tmp, path)   # escritura atomica: nunca deja un PGN a medias


FIGURINES = {"K": "♔", "Q": "♕", "R": "♖", "B": "♗", "N": "♘"}


def san_display(san, figurines=True):
    if not figurines or not san:
        return san
    return "".join(FIGURINES.get(ch, ch) for ch in san)


# ---------------------------------------------------------------------------
# Libro de aperturas (openings_data.json, generado por build_openings_book.py)
# ---------------------------------------------------------------------------

OPENINGS_DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "openings_data.json")
_openings_cache = None


def _openings_book():
    global _openings_cache
    if _openings_cache is None:
        try:
            with open(OPENINGS_DATA_PATH, "r", encoding="utf-8") as f:
                _openings_cache = json.load(f)
        except (OSError, ValueError):
            _openings_cache = {}
    return _openings_cache


def classify_position(board):
    entry = _openings_book().get(str(chess.polyglot.zobrist_hash(board)))
    return (entry[0], entry[1]) if entry else (None, None)


def classify_opening(root, upto=None):
    """(eco, nombre) de la posicion catalogada mas profunda de la linea
    principal. Busca por POSICION, asi que detecta transposiciones."""
    if root.fen:
        return None, None
    board = chess.Board()
    best = (None, None)
    for i, node in enumerate(mainline_nodes(root)):
        if i >= 40:
            break
        board.push(node.move)
        eco, name = classify_position(board)
        if name:
            best = (eco, name)
        if node is upto:
            break
    return best


# ---------------------------------------------------------------------------
# Biblioteca: carpetas y partidas en disco
# ---------------------------------------------------------------------------

REPERTOIRE_WHITE = "blancas"
REPERTOIRE_BLACK = "negras"


def sanitize_filename(name):
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    name = re.sub(r"\s+", " ", name).strip().strip(".")
    return name[:100] or "partida"


def unique_path(directory, filename):
    """Ruta completa que todavia no existe dentro de directory."""
    base, ext = os.path.splitext(filename)
    candidate, n = filename, 1
    while os.path.exists(os.path.join(directory, candidate)):
        n += 1
        candidate = f"{base} ({n}){ext}"
    return os.path.join(directory, candidate)


def is_inside_library(path):
    """Seguridad: solo se permite borrar/mover cosas dentro de ~/ChessApp."""
    try:
        real = os.path.realpath(path)
        base = os.path.realpath(APP_DIR)
    except OSError:
        return False
    return real.startswith(base + os.sep)


def filename_for_headers(headers):
    name = headers.get("GameName") or f"{headers.get('White', '?')} vs {headers.get('Black', '?')}"
    date = headers.get("Date", "").replace("?", "").strip(".")
    if date and not headers.get("GameName"):
        name += " " + date
    return sanitize_filename(name) + ".pgn"


def parse_repertoire_header(value):
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def _float_or_none(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _info_from_headers(path, headers, mtime):
    opening = headers.get("Opening", "")
    if not opening and headers.get("ECOUrl"):      # chess.com solo manda la URL
        opening = headers["ECOUrl"].rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
    return {
        "path": path,
        "white": headers.get("White", "?"), "black": headers.get("Black", "?"),
        "white_elo": headers.get("WhiteElo", ""), "black_elo": headers.get("BlackElo", ""),
        "result": headers.get("Result", "*"),
        "date": headers.get("UTCDate") or headers.get("Date", ""),
        "eco": headers.get("ECO", ""), "opening": opening,
        "event": headers.get("Event", ""),
        "time_control": classify_time_control(headers.get("TimeControl", "")),
        "name": headers.get("GameName", ""),
        "repertoire": parse_repertoire_header(headers.get("Repertoire", "")),
        "white_accuracy": _float_or_none(headers.get("WhiteAccuracy")),
        "black_accuracy": _float_or_none(headers.get("BlackAccuracy")),
        "mtime": mtime,
    }


class GameIndex:
    """Cache en disco de los headers de cada .pgn (clave: ruta + fecha
    de modificacion) para que listar miles de partidas sea instantaneo
    a partir de la segunda vez."""

    def __init__(self):
        self.entries = {}
        self.dirty = False
        try:
            with open(INDEX_PATH, "r", encoding="utf-8") as f:
                self.entries = json.load(f)
        except (OSError, ValueError):
            self.entries = {}

    def info(self, path):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return None
        cached = self.entries.get(path)
        if cached and cached.get("mtime") == mtime:
            return cached
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                headers = chess.pgn.read_headers(f)
        except OSError:
            return None
        if headers is None:
            return None
        info = _info_from_headers(path, headers, mtime)
        self.entries[path] = info
        self.dirty = True
        return info

    def list_games(self, directory, recursive=True):
        games = []
        if not os.path.isdir(directory):
            return games
        for folder, dirs, files in os.walk(directory):
            for filename in files:
                if filename.lower().endswith(".pgn"):
                    info = self.info(os.path.join(folder, filename))
                    if info:
                        games.append(info)
            if not recursive:
                break
        games.sort(key=lambda g: (g["date"], g["mtime"]), reverse=True)
        return games

    def save(self):
        if not self.dirty:
            return
        self.entries = {p: e for p, e in self.entries.items() if os.path.exists(p)}
        try:
            with open(INDEX_PATH, "w", encoding="utf-8") as f:
                json.dump(self.entries, f)
            self.dirty = False
        except OSError:
            pass


def set_game_headers(path, updates):
    """Cambia headers de un .pgn sin tocar jugadas/variantes."""
    loaded = read_game_file(path)
    if loaded is None:
        return False
    root, headers = loaded
    for key, value in updates.items():
        if value:
            headers[key] = value
        else:
            headers.pop(key, None)
    try:
        write_game_file(path, root, headers)
    except OSError:
        return False
    return True


def split_pgn_text(text):
    parts = re.split(r"(?m)^(?=\[Event )", text.strip())
    return [p.strip() for p in parts if p.strip()]


def save_pgn_texts(pgn_texts, target_dir):
    """Guarda cada texto PGN como un archivo propio en target_dir.
    Devuelve la lista de rutas creadas."""
    os.makedirs(target_dir, exist_ok=True)
    paths = []
    for text in pgn_texts:
        text = re.sub(r"\[%(clk|emt|timestamp)[^\]]*\]", "", text)   # los [%eval] se conservan
        text = re.sub(r"\{\s*\}", "", text)
        try:
            headers = chess.pgn.read_headers(io.StringIO(text))
        except Exception:
            headers = None
        if headers is None:
            continue
        path = unique_path(target_dir, filename_for_headers(dict(headers)))
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.strip() + "\n")
            paths.append(path)
        except OSError:
            pass
    return paths


def import_pgn_file(source_path, target_dir):
    """Importa un .pgn con una o muchas partidas: una partida = un archivo."""
    with open(source_path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    return save_pgn_texts(split_pgn_text(text), target_dir)


def folder_game_count(directory):
    total = 0
    for _folder, _dirs, files in os.walk(directory):
        total += sum(1 for name in files if name.lower().endswith(".pgn"))
    return total


# ---------------------------------------------------------------------------
# Referencia local: que se jugo en TUS partidas desde una posicion
# ---------------------------------------------------------------------------

def build_position_index(paths, max_plies=40, should_stop=None):
    """Recorre las partidas dadas y devuelve
        { zobrist: { uci: [san, blancas_ganan, tablas, negras_ganan] } }
    Solo las primeras max_plies jugadas de la linea principal."""
    index = {}
    result_slot = {"1-0": 1, "1/2-1/2": 2, "0-1": 3}
    for path in paths:
        if should_stop and should_stop():
            break
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                game = chess.pgn.read_game(f)
        except OSError:
            continue
        if game is None:
            continue
        slot = result_slot.get(game.headers.get("Result", "*"))
        board = game.board()
        for i, move in enumerate(game.mainline_moves()):
            if i >= max_plies:
                break
            key = chess.polyglot.zobrist_hash(board)
            entry = index.setdefault(key, {}).setdefault(move.uci(), [board.san(move), 0, 0, 0])
            if slot:
                entry[slot] += 1
            else:
                entry.append(0)   # partida sin resultado: cuenta aparte
            board.push(move)
    return index


def local_reference(index, board):
    """Formato igual al del explorador de lichess, para pintar con el mismo codigo."""
    moves = []
    for uci, entry in index.get(chess.polyglot.zobrist_hash(board), {}).items():
        moves.append({"uci": uci, "san": entry[0], "white": entry[1], "draws": entry[2],
                      "black": entry[3], "extra": len(entry) - 4})
    moves.sort(key=lambda m: m["white"] + m["draws"] + m["black"] + m["extra"], reverse=True)
    return {"moves": moves,
            "white": sum(m["white"] for m in moves), "draws": sum(m["draws"] for m in moves),
            "black": sum(m["black"] for m in moves), "opening": None}


# ---------------------------------------------------------------------------
# Internet: descargas de chess.com / lichess y explorador de aperturas
# ---------------------------------------------------------------------------

HTTP_USER_AGENT = "ChessStudio/2.0 (uso personal, proyecto de estudio)"


def _http_get(url, headers=None, timeout=30):
    all_headers = {"User-Agent": HTTP_USER_AGENT}
    all_headers.update(headers or {})
    req = urllib.request.Request(url, headers=all_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def fetch_chesscom_games(username, max_games, progress_cb=None):
    """Hasta max_games partidas de chess.com, de la mas reciente hacia atras."""
    user = urllib.parse.quote(username.lower())
    archives = json.loads(_http_get(f"https://api.chess.com/pub/player/{user}/games/archives"))["archives"]
    pgns = []
    for archive_url in reversed(archives):
        data = json.loads(_http_get(archive_url))
        for game in reversed(data.get("games", [])):
            if game.get("pgn"):
                pgns.append(game["pgn"])
                if progress_cb:
                    progress_cb(len(pgns), max_games)
                if len(pgns) >= max_games:
                    return pgns
    return pgns


def fetch_lichess_games(username, max_games, progress_cb=None):
    user = urllib.parse.quote(username)
    text = _http_get(f"https://lichess.org/api/games/user/{user}?max={max_games}&opening=true",
                     {"Accept": "application/x-chess-pgn"}, timeout=90)
    games = split_pgn_text(text)
    if progress_cb:
        progress_cb(len(games), max_games)
    return games[:max_games]


def fetch_opening_explorer(fen, source="lichess", token="", timeout=12):
    """Consulta el explorador de lichess ('lichess' o 'masters')."""
    query = urllib.parse.urlencode({"fen": fen, "moves": "12", "topGames": "0", "recentGames": "0"})
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return json.loads(_http_get(f"https://explorer.lichess.ovh/{source}?{query}", headers, timeout))


def today_pgn_date():
    return datetime.date.today().strftime("%Y.%m.%d")
