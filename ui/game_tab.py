"""
game_tab.py - Una pestana de partida: tablero + notacion + motor +
explorador + grafica. Cada partida abierta es un GameTab independiente
(como las ventanas de tablero de ChessBase).
"""

import io
import os

import chess
import chess.pgn
from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QLabel, QFrame,
                               QToolButton, QPushButton, QPlainTextEdit, QTabWidget, QMenu,
                               QMessageBox, QDialog)

from chess_core import (MoveNode, board_at_node, mainline_nodes, promote_variation, delete_node,
                        tree_from_pgn, tree_to_pgn, read_game_file, write_game_file,
                        classify_opening, format_eval_cp, analyze_mainline, unique_path,
                        filename_for_headers, parse_repertoire_header, my_usernames,
                        find_stockfish, GAMES_DIR)
from . import theme
from .board import BoardWidget, EvalBar
from .panels import NotationView, EnginePanel, ExplorerPanel, EvalGraph
from .dialogs import GameDetailsDialog, PositionSetupDialog
from .engine import Task, open_engine


class BoardArea(QWidget):
    """Coloca la barra de evaluacion pegada al tablero y mantiene el
    tablero cuadrado y centrado sin importar el tamano de la ventana."""

    BAR, GAP = 22, 8

    def __init__(self, eval_bar, board):
        super().__init__()
        self.eval_bar, self.board = eval_bar, board
        eval_bar.setParent(self)
        board.setParent(self)
        self.setMinimumSize(320, 280)

    def resizeEvent(self, _event):
        side = max(64, min(self.width() - self.BAR - self.GAP, self.height()) // 8 * 8)
        x = (self.width() - side - self.BAR - self.GAP) // 2
        y = (self.height() - side) // 2
        self.eval_bar.setGeometry(x, y, self.BAR, side)
        self.board.setGeometry(x + self.BAR + self.GAP, y, side, side)


def _panel():
    frame = QFrame()
    frame.setObjectName("panel")
    return frame


class GameTab(QWidget):
    title_changed = Signal()
    saved = Signal(str)                 # ruta del archivo guardado

    def __init__(self, ctx, save_dir=None):
        """ctx = la ventana principal (da config, motor y barra de estado)."""
        super().__init__()
        self.ctx = ctx
        self.root = MoveNode()
        self.current = self.root
        self.board = chess.Board()
        self.headers = {}
        self.path = None
        self.save_dir = save_dir or GAMES_DIR
        self.modified = False
        self.review_task = None
        self._loading_comment = False
        self.setFocusPolicy(Qt.StrongFocus)
        self._build_ui()
        self.apply_config()
        self.refresh_all()

    # ------------------------------------------------------------------
    # Interfaz
    # ------------------------------------------------------------------
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        # --- encabezado: jugadores, resultado, apertura ---
        head = QHBoxLayout()
        self.players_label = QLabel("")
        self.players_label.setObjectName("title")
        self.opening_label = QLabel("")
        self.opening_label.setObjectName("muted")
        self.accuracy_label = QLabel("")
        self.accuracy_label.setStyleSheet(f"color: {theme.SUCCESS}; font-weight: 600;")
        head.addWidget(self.players_label)
        head.addSpacing(14)
        head.addWidget(self.opening_label, 1)
        head.addWidget(self.accuracy_label)
        self.rep_white_btn = QPushButton("Rep. blancas")
        self.rep_black_btn = QPushButton("Rep. negras")
        for btn, color in ((self.rep_white_btn, "blancas"), (self.rep_black_btn, "negras")):
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setToolTip(f"Marcar esta partida como parte de tu repertorio de {color}")
            btn.clicked.connect(lambda _=False, c=color: self.toggle_repertoire(c))
            head.addWidget(btn)
        details_btn = QPushButton("Datos…")
        details_btn.clicked.connect(self.edit_details)
        save_btn = QPushButton("Guardar")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self.save)
        for btn in (details_btn, save_btn):
            btn.setFocusPolicy(Qt.NoFocus)
            head.addWidget(btn)
        outer.addLayout(head)

        splitter = QSplitter(Qt.Horizontal)
        outer.addWidget(splitter, 1)

        # --- izquierda: barra de evaluacion + tablero + navegacion ---
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.eval_bar = EvalBar()
        self.board_widget = BoardWidget()
        self.board_widget.setFocusPolicy(Qt.ClickFocus)
        self.board_widget.move_played.connect(self.play_move)
        self.board_widget.annotations_changed.connect(self._mark_modified)
        self.board_widget.wheel_step.connect(lambda d: self.step(d))
        left_layout.addWidget(BoardArea(self.eval_bar, self.board_widget), 1)

        nav = QHBoxLayout()
        for text, tip, slot in (("⏮", "Inicio (Home)", self.go_start),
                                ("◀", "Anterior (←)", lambda: self.step(-1)),
                                ("▶", "Siguiente (→)", lambda: self.step(1)),
                                ("⏭", "Final (End)", self.go_end),
                                ("⇅", "Girar tablero (F)", self.flip)):
            btn = QToolButton()
            btn.setObjectName("nav")
            btn.setText(text)
            btn.setToolTip(tip)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(slot)
            nav.addWidget(btn)
        self.status_label = QLabel("")
        self.status_label.setObjectName("muted")
        nav.addSpacing(10)
        nav.addWidget(self.status_label, 1)
        left_layout.addLayout(nav)
        splitter.addWidget(left)

        # --- derecha: notacion + comentario, y abajo motor/explorador/grafica ---
        right = QSplitter(Qt.Vertical)
        notation_panel = _panel()
        np_layout = QVBoxLayout(notation_panel)
        np_layout.setContentsMargins(1, 1, 1, 1)
        np_layout.setSpacing(0)
        self.notation = NotationView()
        self.notation.setFocusPolicy(Qt.NoFocus)
        self.notation.node_clicked.connect(self.goto)
        self.notation.menu_requested.connect(self._notation_menu)
        self.comment_edit = QPlainTextEdit()
        self.comment_edit.setObjectName("comment")
        self.comment_edit.setPlaceholderText("Comentario de esta jugada… (se guarda solo)")
        self.comment_edit.setFixedHeight(64)
        self.comment_edit.textChanged.connect(self._comment_changed)
        self._comment_timer = QTimer(self)
        self._comment_timer.setSingleShot(True)
        self._comment_timer.setInterval(500)
        self._comment_timer.timeout.connect(lambda: self.notation.render(self.root, self.current))
        np_layout.addWidget(self.notation, 1)
        np_layout.addWidget(self.comment_edit)
        right.addWidget(notation_panel)

        tools_panel = _panel()
        tp_layout = QVBoxLayout(tools_panel)
        tp_layout.setContentsMargins(1, 1, 1, 1)
        self.tabs = QTabWidget()
        self.tabs.setFocusPolicy(Qt.NoFocus)
        self.engine_panel = EnginePanel()
        self.engine_panel.toggled.connect(self.ctx.set_engine_enabled)
        self.engine_panel.move_chosen.connect(self.play_move)
        self.explorer = ExplorerPanel()
        self.explorer.move_chosen.connect(self.play_move)
        graph_page = QWidget()
        gp_layout = QVBoxLayout(graph_page)
        gp_layout.setContentsMargins(4, 4, 4, 8)
        self.graph = EvalGraph()
        self.graph.node_clicked.connect(self.goto)
        self.review_btn = QPushButton("Revision completa")
        self.review_btn.setToolTip("El motor revisa toda la linea principal y calcula la precision (Ctrl+R)")
        self.review_btn.clicked.connect(self.review_full)
        self.review_info = QLabel("")
        self.review_info.setObjectName("muted")
        row = QHBoxLayout()
        row.setContentsMargins(8, 0, 8, 0)
        row.addWidget(self.review_btn)
        row.addWidget(self.review_info, 1)
        gp_layout.addWidget(self.graph, 1)
        gp_layout.addLayout(row)
        self.tabs.addTab(self.engine_panel, "Motor")
        self.tabs.addTab(self.explorer, "Explorador")
        self.tabs.addTab(graph_page, "Revision")
        for widget in (self.engine_panel.lines, self.explorer.table, self.explorer.source,
                       self.engine_panel.toggle_btn, self.review_btn):
            widget.setFocusPolicy(Qt.NoFocus)
        tp_layout.addWidget(self.tabs)
        right.addWidget(tools_panel)
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 2)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([760, 520])

    def apply_config(self):
        config = self.ctx.config
        self.board_widget.theme_name = config.get("board_theme", "Azul")
        self.notation.figurines = bool(config.get("figurines", True))
        self.explorer.set_config(config)
        self.explorer.request_index = self.ctx.ensure_local_index
        self.engine_panel.set_enabled_state(self.ctx.engine_enabled)
        self.board_widget.update()
        self.notation.render(self.root, self.current)

    # ------------------------------------------------------------------
    # Cargar / crear partidas
    # ------------------------------------------------------------------
    def load_tree(self, root, headers, path=None):
        self.root, self.headers, self.path = root, dict(headers), path
        self.current = root
        self.board = board_at_node(root)
        self.modified = False
        if path:
            self.save_dir = os.path.dirname(path)
        mine = my_usernames(self.ctx.config)
        if mine and self.headers.get("Black", "").lower() in mine:
            self.board_widget.flipped = True
        self.refresh_all()

    def load_path(self, path):
        loaded = read_game_file(path)
        if loaded is None:
            QMessageBox.warning(self, "No se pudo abrir", f"No es un PGN valido:\n{path}")
            return False
        self.load_tree(loaded[0], loaded[1], path)
        return True

    def load_pgn_text(self, text):
        try:
            game = chess.pgn.read_game(io.StringIO(text))
        except Exception:                       # noqa: BLE001
            game = None
        if game is None or (not game.variations and not game.headers.get("FEN")):
            return False
        root, headers = tree_from_pgn(game)
        self.load_tree(root, headers, None)
        self.modified = True
        self.title_changed.emit()
        return True

    def setup_position(self):
        dialog = PositionSetupDialog(self.board, self)
        if dialog.exec() != QDialog.Accepted:
            return
        if self.root.children and QMessageBox.question(
                self, "Posicion personalizada",
                "Esto reemplaza las jugadas actuales de esta pestana. ¿Continuar?") != QMessageBox.Yes:
            return
        root = MoveNode()
        board = dialog.result_board()
        root.fen = None if board.fen() == chess.STARTING_FEN else board.fen()
        self.load_tree(root, {}, None)

    def title(self):
        name = self.headers.get("GameName")
        if not name:
            white, black = self.headers.get("White"), self.headers.get("Black")
            name = f"{white} – {black}" if white and black else "Partida nueva"
        return ("● " if self.modified else "") + name[:38]

    # ------------------------------------------------------------------
    # Refrescos
    # ------------------------------------------------------------------
    def refresh_all(self):
        """El ARBOL cambio (jugada nueva, carga, borrado...)."""
        self.notation.render(self.root, self.current)
        self._update_header()
        self.refresh_position()
        self.title_changed.emit()

    def refresh_position(self):
        """Solo cambio la jugada en la que estamos parados."""
        node = self.current
        self.board_widget.set_position(self.board, node.move, node.marks, node.arrows)
        self.board_widget.set_engine_moves([])
        self.notation.set_current(node if node.parent else None)
        self._loading_comment = True
        self.comment_edit.setPlainText(node.comment)
        self._loading_comment = False
        self.graph.set_game(self.root, node)
        self._update_status()
        self._update_eval_bar(None)
        self.explorer.local_index = self.ctx.local_index
        self.explorer.set_board(self.board)
        eco, name = classify_opening(self.root, upto=node if node.is_mainline() else None)
        if not name:
            eco, name = self.headers.get("ECO", ""), self.headers.get("Opening", "")
        self.opening_label.setText(f"{eco or ''}  {name or ''}".strip())
        self.request_analysis()

    def _update_header(self):
        h = self.headers

        def player(color):
            name = h.get(color, "?") or "?"
            elo = h.get(color + "Elo", "")
            return f"{name} ({elo})" if elo and elo != "?" else name
        result = h.get("Result", "*")
        text = f"○ {player('White')}   –   ● {player('Black')}"
        if result != "*":
            text += f"     {result.replace('1/2-1/2', '½-½')}"
        self.players_label.setText(h.get("GameName") or text)
        self.players_label.setToolTip(text)
        wa, ba = h.get("WhiteAccuracy"), h.get("BlackAccuracy")
        self.accuracy_label.setText(f"Precision  {wa}% / {ba}%" if wa and ba else "")
        rep = parse_repertoire_header(h.get("Repertoire", ""))
        self.rep_white_btn.setChecked("blancas" in rep)
        self.rep_black_btn.setChecked("negras" in rep)

    def _update_status(self):
        b = self.board
        if b.is_checkmate():
            text = "Jaque mate. Ganan las " + ("negras." if b.turn == chess.WHITE else "blancas.")
        elif b.is_stalemate():
            text = "Tablas por ahogado."
        elif b.is_insufficient_material():
            text = "Tablas por material insuficiente."
        else:
            text = "Juegan " + ("blancas" if b.turn == chess.WHITE else "negras")
            if b.is_check():
                text += " · jaque"
        review = self.current.review
        if review:
            text += (f"      {review['label']}:  {format_eval_cp(review['eval_before'])} → "
                     f"{format_eval_cp(review['eval_after'])}")
        self.status_label.setText(text)

    def _update_eval_bar(self, cp):
        if cp is None and self.current.review:
            cp = self.current.review["eval_after"]
        self.eval_bar.flipped = self.board_widget.flipped
        self.eval_bar.set_cp(cp)

    def _mark_modified(self):
        if not self.modified:
            self.modified = True
            self.title_changed.emit()

    # ------------------------------------------------------------------
    # Jugar y navegar
    # ------------------------------------------------------------------
    def play_move(self, move):
        if move not in self.board.legal_moves:
            return
        existing = self.current.find_child(move)
        if existing is not None:
            self.goto(existing)
            return
        node = self.current.add_child(move, self.board.san(move))
        self.current = node
        self.board.push(move)
        self._mark_modified()
        self.notation.render(self.root, self.current)
        self.refresh_position()

    def goto(self, node):
        if node is None or node is self.current:
            return
        self.current = node
        self.board = board_at_node(node)
        self.refresh_position()

    def step(self, direction):
        if direction < 0 and self.current.parent is not None:
            self.goto(self.current.parent)
        elif direction > 0 and self.current.children:
            self.goto(self.current.children[0])

    def go_start(self):
        self.goto(self.root)

    def go_end(self):
        node = self.current
        while node.children:
            node = node.children[0]
        self.goto(node)

    def switch_variation(self, direction):
        parent = self.current.parent
        if parent is None:
            return
        index = parent.children.index(self.current) + direction
        if 0 <= index < len(parent.children):
            self.goto(parent.children[index])

    def flip(self):
        self.board_widget.flip()
        self._update_eval_bar(self.eval_bar.cp)
        self.eval_bar.update()

    def keyPressEvent(self, event):
        key = event.key()
        actions = {Qt.Key_Left: lambda: self.step(-1), Qt.Key_Right: lambda: self.step(1),
                   Qt.Key_Up: lambda: self.switch_variation(-1),
                   Qt.Key_Down: lambda: self.switch_variation(1),
                   Qt.Key_Home: self.go_start, Qt.Key_End: self.go_end}
        if key in actions:
            actions[key]()
        elif key == Qt.Key_Escape:
            self.setFocus()
        else:
            super().keyPressEvent(event)

    # ------------------------------------------------------------------
    # Notacion: comentarios, simbolos, variantes
    # ------------------------------------------------------------------
    def _comment_changed(self):
        if self._loading_comment:
            return
        self.current.comment = self.comment_edit.toPlainText().strip()
        self._mark_modified()
        self._comment_timer.start()

    def _notation_menu(self, node, global_pos):
        menu = QMenu(self)
        if node is not None:
            self.goto(node)
            for symbol in ("!", "?", "!!", "??", "!?", "?!"):
                action = menu.addAction(f"Marcar  {symbol}")
                action.triggered.connect(lambda _=False, s=symbol: self._set_nag(node, s))
            menu.addAction("Quitar simbolo").triggered.connect(lambda: self._set_nag(node, ""))
            menu.addSeparator()
            promote = menu.addAction("Subir variante (hacerla principal)")
            promote.setEnabled(not node.is_mainline())
            promote.triggered.connect(lambda: self._promote(node))
            menu.addAction("Borrar desde esta jugada").triggered.connect(lambda: self._delete(node))
            menu.addAction("Borrar flechas y marcas de esta posicion").triggered.connect(self.clear_drawings)
            menu.addSeparator()
        menu.addAction("Copiar PGN").triggered.connect(self.copy_pgn)
        menu.addAction("Copiar FEN").triggered.connect(self.copy_fen)
        toggle = menu.addAction("Mostrar colores de la revision")
        toggle.setCheckable(True)
        toggle.setChecked(self.notation.show_review)
        toggle.triggered.connect(self._toggle_review_colors)
        menu.exec(global_pos)

    def _set_nag(self, node, symbol):
        node.nag = symbol
        self._mark_modified()
        self.notation.render(self.root, self.current)

    def _promote(self, node):
        if promote_variation(node):
            self._mark_modified()
            self.refresh_all()

    def _delete(self, node):
        parent = delete_node(node)
        cur = self.current
        while cur is not None and cur is not node:      # estabamos dentro de lo borrado?
            cur = cur.parent
        if cur is node:
            self.current = parent
            self.board = board_at_node(parent)
        self._mark_modified()
        self.refresh_all()

    def clear_drawings(self):
        self.current.marks.clear()
        self.current.arrows.clear()
        self._mark_modified()
        self.board_widget.update()

    def _toggle_review_colors(self, on):
        self.notation.show_review = on
        self.notation.render(self.root, self.current)

    def copy_pgn(self):
        QGuiApplication.clipboard().setText(str(tree_to_pgn(self.root, self.headers)))
        self.ctx.status("PGN copiado al portapapeles")

    def copy_fen(self):
        QGuiApplication.clipboard().setText(self.board.fen())
        self.ctx.status("FEN copiado al portapapeles")

    # ------------------------------------------------------------------
    # Guardar
    # ------------------------------------------------------------------
    def edit_details(self):
        _eco, name = classify_opening(self.root)
        dialog = GameDetailsDialog(self.headers, name or "", self)
        if dialog.exec() != QDialog.Accepted:
            return False
        for key, value in dialog.values().items():
            if value:
                self.headers[key] = value
            else:
                self.headers.pop(key, None)
        self._mark_modified()
        self._update_header()
        self.title_changed.emit()
        return True

    def save(self):
        """Guarda en su archivo; si es nueva, pide los datos y crea el
        archivo en la carpeta desde la que se abrio la pestana."""
        if self.path is None:
            if not self.edit_details():
                return False
            os.makedirs(self.save_dir, exist_ok=True)
            self.path = unique_path(self.save_dir, filename_for_headers(self.headers))
        eco, name = classify_opening(self.root)
        if name and not self.headers.get("Opening"):
            self.headers["Opening"] = name
        if eco and not self.headers.get("ECO"):
            self.headers["ECO"] = eco
        try:
            write_game_file(self.path, self.root, self.headers)
        except OSError as exc:
            QMessageBox.critical(self, "No se pudo guardar", str(exc))
            return False
        self.modified = False
        self.title_changed.emit()
        self.saved.emit(self.path)
        self.ctx.status(f"Guardado en {self.path}")
        return True

    def save_copy_to(self, directory):
        self.path, self.save_dir = None, directory
        return self.save()

    def toggle_repertoire(self, color):
        rep = set(parse_repertoire_header(self.headers.get("Repertoire", "")))
        rep.symmetric_difference_update({color})
        if rep:
            self.headers["Repertoire"] = ",".join(sorted(rep))
        else:
            self.headers.pop("Repertoire", None)
        self._mark_modified()
        self._update_header()
        if self.path is not None or self.root.children:
            self.save()

    def confirm_close(self):
        """True si se puede cerrar la pestana."""
        if not self.modified or not (self.root.children or self.root.fen):
            return True
        box = QMessageBox(self)
        box.setWindowTitle("Cambios sin guardar")
        box.setText(f"¿Guardar los cambios de “{self.title().lstrip('● ')}”?")
        save = box.addButton("Guardar", QMessageBox.AcceptRole)
        box.addButton("No guardar", QMessageBox.DestructiveRole)
        cancel = box.addButton("Cancelar", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is cancel:
            return False
        if box.clickedButton() is save:
            return self.save()
        return True

    # ------------------------------------------------------------------
    # Motor en vivo y revision completa
    # ------------------------------------------------------------------
    def request_analysis(self):
        if not self.ctx.engine_enabled or self.ctx.current_game_tab() is not self:
            return
        if self.board.is_game_over():
            self.ctx.engine.stop()
            self.engine_panel.show_message("Partida terminada")
            return
        self.ctx.engine.analyse(self.board)

    def on_engine_update(self):
        board, lines = self.ctx.engine.snapshot()
        if board is None or not lines or board.fen() != self.board.fen():
            return
        self.engine_panel.show_lines(board, lines, self.notation.figurines)
        self.board_widget.set_engine_moves([line["pv"][0] for line in lines])
        self._update_eval_bar(lines[0]["cp"])

    def on_engine_toggled(self, on):
        self.engine_panel.set_enabled_state(on)
        if not on:
            self.board_widget.set_engine_moves([])
            self._update_eval_bar(None)
        else:
            self.request_analysis()

    def review_full(self):
        if self.review_task is not None:
            self.review_task.cancel()
            self.review_task = None
            self.review_btn.setText("Revision completa")
            self.review_info.setText("Cancelada")
            return
        if not self.root.children:
            self.ctx.status("No hay jugadas que revisar")
            return
        path = find_stockfish(self.ctx.config) or self.ctx.ask_engine_path()
        if not path:
            return
        config, root = dict(self.ctx.config), self.root
        self.tabs.setCurrentIndex(2)

        def work(task):
            engine = open_engine(path, config)
            try:
                return analyze_mainline(
                    engine, root, float(config.get("review_time", 0.4)),
                    progress_cb=lambda done, total: task.report(f"Revisando… {done}/{total}"),
                    should_stop=lambda: task.cancelled)
            finally:
                engine.quit()

        task = Task(work, self)
        task.progress.connect(self.review_info.setText)
        task.finished.connect(self._review_done)
        task.failed.connect(lambda msg: (self._review_reset(), QMessageBox.warning(self, "Revision", msg)))
        self.review_task = task
        self.review_btn.setText("Cancelar revision")
        task.start()

    def _review_reset(self):
        self.review_task = None
        self.review_btn.setText("Revision completa")
        self.review_info.setText("")

    def _review_done(self, result):
        self._review_reset()
        white_acc, black_acc, _evals = result
        if white_acc is not None and black_acc is not None:
            self.headers["WhiteAccuracy"] = f"{white_acc:.1f}"
            self.headers["BlackAccuracy"] = f"{black_acc:.1f}"
        counts = {"inaccuracy": 0, "mistake": 0, "blunder": 0}
        for node in mainline_nodes(self.root):
            if node.review and node.review["key"] in counts:
                counts[node.review["key"]] += 1
        self.review_info.setText(f"{counts['inaccuracy']} imprecisiones · {counts['mistake']} errores"
                                 f" · {counts['blunder']} errores graves")
        self.refresh_all()
        if self.path is not None:       # la precision queda guardada en el PGN
            self.save()
        else:
            self._mark_modified()
