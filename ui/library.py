"""
library.py - La "base de datos": arbol de carpetas y estudios a la
izquierda, lista de partidas al centro y vista previa a la derecha.

Todo son carpetas y archivos .pgn normales dentro de ~/ChessApp:
    partidas/...                       partidas sueltas y descargadas
    estudios/<Libro>/<Capitulo>/...    tus estudios
"Repertorio blancas/negras" son filtros (partidas marcadas), no carpetas.
"""

import os
import shutil

import chess
from PySide6.QtCore import (Qt, Signal, QAbstractTableModel, QModelIndex, QSortFilterProxyModel,
                            QFile, QUrl)
from PySide6.QtGui import QDesktopServices, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QTreeWidget,
                               QTreeWidgetItem, QTableView, QLineEdit, QPushButton, QLabel, QMenu,
                               QInputDialog, QMessageBox, QHeaderView, QAbstractItemView, QFrame,
                               QToolButton, QDialog)

from chess_core import (APP_DIR, GAMES_DIR, STUDIES_DIR, REPERTOIRE_WHITE, REPERTOIRE_BLACK, read_game_file,
                        mainline_nodes, board_at_node, sanitize_filename, is_inside_library,
                        set_game_headers, folder_game_count, my_usernames, unique_path)
from . import theme
from .board import BoardWidget
from .dialogs import FolderPickDialog

COLUMNS = [("Blancas", "white"), ("Elo", "white_elo"), ("Negras", "black"), ("Elo", "black_elo"),
           ("Res.", "result"), ("Fecha", "date"), ("ECO", "eco"), ("Apertura", "opening"),
           ("Ritmo", "time_control"), ("Prec. B", "white_accuracy"), ("Prec. N", "black_accuracy"),
           ("Titulo", "name"), ("Carpeta", "folder")]
RESULT_TEXT = {"1-0": "1-0", "0-1": "0-1", "1/2-1/2": "½-½", "*": "*"}


class GamesModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.games = []
        self.mine = set()

    def set_games(self, games, mine):
        self.beginResetModel()
        self.games, self.mine = games, mine
        self.endResetModel()

    def rowCount(self, _parent=QModelIndex()):
        return len(self.games)

    def columnCount(self, _parent=QModelIndex()):
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return COLUMNS[section][0]
        return None

    def data(self, index, role=Qt.DisplayRole):
        game = self.games[index.row()]
        key = COLUMNS[index.column()][1]
        value = game.get(key)
        if role == Qt.DisplayRole:
            if key == "result":
                return RESULT_TEXT.get(value, value)
            if key in ("white_accuracy", "black_accuracy"):
                return f"{value:.0f}%" if value is not None else ""
            if key == "date":
                return (value or "").replace("????.??.??", "")
            return value or ""
        if role == Qt.UserRole:                 # valor para ordenar
            if key in ("white_elo", "black_elo"):
                return int(value) if str(value).isdigit() else 0
            if key in ("white_accuracy", "black_accuracy"):
                return value if value is not None else -1.0
            return (value or "").lower()
        if role == Qt.TextAlignmentRole and key in ("white_elo", "black_elo", "result", "eco",
                                                    "white_accuracy", "black_accuracy"):
            return int(Qt.AlignCenter)
        if role == Qt.ForegroundRole:
            if key in ("white", "black") and (value or "").lower() in self.mine:
                return QColor(theme.ACCENT)
            if key in ("white_elo", "black_elo", "folder", "eco", "date", "time_control"):
                return QColor(theme.TEXT_MUTED)
            if key in ("white_accuracy", "black_accuracy") and value is not None:
                return QColor(theme.SUCCESS if value >= 85 else theme.WARNING if value >= 70 else theme.ORANGE)
        return None


class LibraryView(QWidget):
    open_game = Signal(str)                 # ruta
    new_game = Signal(str)                  # carpeta donde se guardara
    download_requested = Signal(str)
    import_requested = Signal(str)
    analyze_requested = Signal(list)        # rutas
    changed = Signal()                      # algo se movio/borro/renombro

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.index = ctx.index
        self.current_key = GAMES_DIR        # carpeta o "rep:blancas"/"rep:negras"
        self._preview_nodes = []
        self._preview_pos = 0
        self._preview_root = None
        self._build_ui()
        self.reload()

    # ------------------------------------------------------------------
    def _build_ui(self):
        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        splitter = QSplitter(Qt.Horizontal)
        outer.addWidget(splitter)

        # --- arbol ---
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel("BIBLIOTECA")
        label.setObjectName("section")
        left_layout.addWidget(label)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.setIndentation(16)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.currentItemChanged.connect(self._tree_selected)
        left_layout.addWidget(self.tree, 1)
        new_folder = QPushButton("+  Nueva carpeta / libro")
        new_folder.clicked.connect(lambda: self.create_folder(self._current_dir()))
        left_layout.addWidget(new_folder)
        splitter.addWidget(left)

        # --- lista de partidas ---
        center = QWidget()
        c_layout = QVBoxLayout(center)
        c_layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.folder_label = QLabel("")
        self.folder_label.setObjectName("title")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar jugador, apertura, ECO, fecha…  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(340)
        bar.addWidget(self.folder_label)
        bar.addStretch(1)
        bar.addWidget(self.search)
        for text, primary, slot in (
                ("Nueva partida", True, lambda: self.new_game.emit(self._current_dir())),
                ("Descargar…", False, lambda: self.download_requested.emit(self._current_dir())),
                ("Importar PGN…", False, lambda: self.import_requested.emit(self._current_dir()))):
            btn = QPushButton(text)
            if primary:
                btn.setObjectName("primary")
            btn.clicked.connect(slot)
            bar.addWidget(btn)
        c_layout.addLayout(bar)
        self.summary = QLabel("")
        self.summary.setObjectName("muted")
        c_layout.addWidget(self.summary)

        self.model = GamesModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.UserRole)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)
        self.search.textChanged.connect(self._filter_changed)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.doubleClicked.connect(lambda _i: self._open_selected())
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_preview())
        self.table.sortByColumn(5, Qt.DescendingOrder)
        for col, width in enumerate((140, 56, 140, 56, 52, 96, 48, 200, 100, 62, 62, 130, 110)):
            self.table.setColumnWidth(col, width)
        QShortcut(QKeySequence(Qt.Key_Return), self.table, self._open_selected, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_Delete), self.table, self.delete_selected, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_F2), self.table, self.rename_selected, context=Qt.WidgetShortcut)
        c_layout.addWidget(self.table, 1)
        splitter.addWidget(center)

        # --- vista previa ---
        right = QFrame()
        right.setObjectName("panel")
        r_layout = QVBoxLayout(right)
        r_layout.setContentsMargins(12, 12, 12, 12)
        self.preview_title = QLabel("Selecciona una partida")
        self.preview_title.setObjectName("title")
        self.preview_title.setWordWrap(True)
        self.preview_info = QLabel("")
        self.preview_info.setObjectName("muted")
        self.preview_info.setWordWrap(True)
        self.preview_board = BoardWidget(interactive=False)
        self.preview_board.setMinimumSize(200, 200)
        self.preview_board.wheel_step.connect(self._preview_step)
        nav = QHBoxLayout()
        for text, delta in (("⏮", -999), ("◀", -1), ("▶", 1), ("⏭", 999)):
            btn = QToolButton()
            btn.setObjectName("nav")
            btn.setText(text)
            btn.clicked.connect(lambda _=False, d=delta: self._preview_step(d))
            nav.addWidget(btn)
        self.preview_move = QLabel("")
        self.preview_move.setObjectName("muted")
        nav.addWidget(self.preview_move, 1)
        self.open_btn = QPushButton("Abrir en tablero")
        self.open_btn.setObjectName("primary")
        self.open_btn.clicked.connect(self._open_selected)
        r_layout.addWidget(self.preview_title)
        r_layout.addWidget(self.preview_info)
        r_layout.addWidget(self.preview_board, 1)
        r_layout.addLayout(nav)
        r_layout.addWidget(self.open_btn)
        splitter.addWidget(right)
        splitter.setSizes([230, 800, 300])
        splitter.setStretchFactor(1, 1)

    # ------------------------------------------------------------------
    # Arbol de carpetas
    # ------------------------------------------------------------------
    def reload(self):
        """Relee el disco: reconstruye el arbol y la lista."""
        expanded = set()

        def collect(item):
            if item.isExpanded():
                expanded.add(item.data(0, Qt.UserRole))
            for i in range(item.childCount()):
                collect(item.child(i))
        for i in range(self.tree.topLevelItemCount()):
            collect(self.tree.topLevelItem(i))
        first_time = self.tree.topLevelItemCount() == 0

        self.tree.blockSignals(True)
        self.tree.clear()
        self.board_theme = self.ctx.config.get("board_theme", "Azul")
        self.preview_board.theme_name = self.board_theme
        to_select = None
        for label, key in (("♟  Partidas", GAMES_DIR), ("☰  Estudios", STUDIES_DIR)):
            top = self._make_item(label, key, folder_game_count(key))
            self.tree.addTopLevelItem(top)
            self._fill(top, key, expanded)
            top.setExpanded(first_time or key in expanded)
        all_games = self.index.list_games(GAMES_DIR) + self.index.list_games(STUDIES_DIR)
        self._all_games = all_games
        for label, rep in (("○  Repertorio blancas", REPERTOIRE_WHITE),
                           ("●  Repertorio negras", REPERTOIRE_BLACK)):
            count = sum(1 for g in all_games if rep in g["repertoire"])
            self.tree.addTopLevelItem(self._make_item(label, "rep:" + rep, count))

        def find(item):
            nonlocal to_select
            if item.data(0, Qt.UserRole) == self.current_key:
                to_select = item
            for i in range(item.childCount()):
                find(item.child(i))
        for i in range(self.tree.topLevelItemCount()):
            find(self.tree.topLevelItem(i))
        if to_select is None:
            to_select = self.tree.topLevelItem(0)
            self.current_key = GAMES_DIR
        self.tree.setCurrentItem(to_select)
        self.tree.blockSignals(False)
        self._load_games()
        self.index.save()

    def _make_item(self, label, key, count):
        item = QTreeWidgetItem([label, str(count) if count else ""])
        item.setData(0, Qt.UserRole, key)
        item.setForeground(1, QColor(theme.TEXT_FAINT))
        item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        return item

    def _fill(self, parent_item, directory, expanded):
        try:
            names = sorted(os.listdir(directory), key=str.lower)
        except OSError:
            return
        for name in names:
            path = os.path.join(directory, name)
            if not os.path.isdir(path) or name.startswith("."):
                continue
            item = self._make_item(name, path, folder_game_count(path))
            parent_item.addChild(item)
            self._fill(item, path, expanded)
            item.setExpanded(path in expanded)

    def _tree_selected(self, item, _previous):
        if item is None:
            return
        self.current_key = item.data(0, Qt.UserRole)
        self._load_games()

    def _current_dir(self):
        """Carpeta real seleccionada (los repertorios no son carpetas)."""
        return GAMES_DIR if self.current_key.startswith("rep:") else self.current_key

    def select_folder(self, directory):
        self.current_key = directory
        self.reload()

    # ------------------------------------------------------------------
    # Lista de partidas
    # ------------------------------------------------------------------
    def _load_games(self):
        key = self.current_key
        if key.startswith("rep:"):
            games = [g for g in self._all_games if key[4:] in g["repertoire"]]
            title, base = "Repertorio " + key[4:], None
        else:
            games = self.index.list_games(key)
            base = key
            root_dir = STUDIES_DIR if key.startswith(STUDIES_DIR) else GAMES_DIR
            rel = os.path.relpath(key, os.path.dirname(root_dir))
            title = rel.replace(os.sep, "  ›  ").capitalize()
        for game in games:
            folder = os.path.dirname(game["path"])
            game["folder"] = "" if base and folder == base else os.path.basename(folder)
        mine = my_usernames(self.ctx.config)
        self.model.set_games(games, mine)
        self.folder_label.setText(title)
        self._games = games
        self._update_summary()
        self._update_preview()

    def _filter_changed(self, text):
        self.proxy.setFilterFixedString(text)
        self._update_summary()

    def _update_summary(self):
        rows = [self.model.games[self.proxy.mapToSource(self.proxy.index(r, 0)).row()]
                for r in range(self.proxy.rowCount())]
        text = f"{len(rows)} partidas"
        mine = self.model.mine
        if mine and rows:
            win = draw = loss = 0
            accs = []
            for g in rows:
                white_me, black_me = g["white"].lower() in mine, g["black"].lower() in mine
                if not (white_me or black_me):
                    continue
                if g["result"] == "1/2-1/2":
                    draw += 1
                elif (g["result"] == "1-0") == white_me and g["result"] in ("1-0", "0-1"):
                    win += 1
                elif g["result"] in ("1-0", "0-1"):
                    loss += 1
                acc = g["white_accuracy"] if white_me else g["black_accuracy"]
                if acc is not None:
                    accs.append(acc)
            played = win + draw + loss
            if played:
                text += (f"   ·   Tu marcador:  +{win}  ={draw}  −{loss}"
                         f"   ({(win + draw / 2) * 100 / played:.0f}%)")
            if accs:
                text += f"   ·   Precision media {sum(accs) / len(accs):.0f}%"
        elif not rows and not self.search.text():
            text = "Carpeta vacia. Crea una partida nueva, descarga de lichess/chess.com o importa un PGN."
        self.summary.setText(text)

    def selected_games(self):
        rows = sorted({self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()})
        return [self.model.games[r] for r in rows]

    def _open_selected(self):
        for game in self.selected_games()[:8]:
            self.open_game.emit(game["path"])

    # ---- vista previa ------------------------------------------------
    def _update_preview(self):
        games = self.selected_games()
        self.open_btn.setEnabled(bool(games))
        if len(games) != 1:
            self.preview_title.setText("Selecciona una partida" if not games
                                       else f"{len(games)} partidas seleccionadas")
            self.preview_info.setText("")
            self.preview_move.setText("")
            self._preview_nodes, self._preview_root = [], None
            self.preview_board.set_position(chess.Board())
            return
        game = games[0]
        loaded = read_game_file(game["path"])
        if loaded is None:
            return
        root, _headers = loaded
        self._preview_root = root
        self._preview_nodes = mainline_nodes(root)
        self._preview_pos = len(self._preview_nodes)
        self.preview_title.setText(game["name"] or f"{game['white']}  –  {game['black']}")
        bits = [RESULT_TEXT.get(game["result"], ""), game["date"], game["time_control"],
                (game["eco"] + " " + game["opening"]).strip(), game["event"]]
        self.preview_info.setText("   ·   ".join(b for b in bits if b and b != "*"))
        self.preview_board.flipped = bool(self.model.mine) and game["black"].lower() in self.model.mine
        self._preview_step(0)

    def _preview_step(self, delta):
        if self._preview_root is None:
            return
        self._preview_pos = max(0, min(len(self._preview_nodes), self._preview_pos + delta))
        node = self._preview_nodes[self._preview_pos - 1] if self._preview_pos else self._preview_root
        self.preview_board.set_position(board_at_node(node), node.move, node.marks, node.arrows)
        self.preview_move.setText(f"Jugada {(self._preview_pos + 1) // 2} de "
                                  f"{(len(self._preview_nodes) + 1) // 2}")

    # ------------------------------------------------------------------
    # Acciones sobre partidas
    # ------------------------------------------------------------------
    def _table_menu(self, pos):
        games = self.selected_games()
        if not games:
            return
        menu = QMenu(self)
        menu.addAction("Abrir en tablero").triggered.connect(self._open_selected)
        if len(games) == 1:
            menu.addAction("Cambiar titulo…  (F2)").triggered.connect(self.rename_selected)
        menu.addAction("Mover a carpeta…").triggered.connect(self.move_selected)
        menu.addSeparator()
        for label, rep in (("repertorio de blancas", REPERTOIRE_WHITE), ("repertorio de negras", REPERTOIRE_BLACK)):
            inside = all(rep in g["repertoire"] for g in games)
            action = menu.addAction(("Quitar del " if inside else "Agregar al ") + label)
            action.triggered.connect(lambda _=False, r=rep, add=not inside: self._set_repertoire(r, add))
        menu.addSeparator()
        menu.addAction(f"Calcular precision con el motor ({len(games)})").triggered.connect(
            lambda: self.analyze_requested.emit([g["path"] for g in games]))
        menu.addAction("Mostrar archivo en el explorador").triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(games[0]["path"]))))
        menu.addSeparator()
        menu.addAction(f"Eliminar ({len(games)})  —  a la papelera").triggered.connect(self.delete_selected)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def rename_selected(self):
        games = self.selected_games()
        if len(games) != 1:
            return
        text, ok = QInputDialog.getText(self, "Titulo de la partida", "Titulo:", text=games[0]["name"])
        if ok:
            set_game_headers(games[0]["path"], {"GameName": text.strip()})
            self._after_change()

    def _set_repertoire(self, rep, add):
        for game in self.selected_games():
            current = set(game["repertoire"])
            current.add(rep) if add else current.discard(rep)
            set_game_headers(game["path"], {"Repertoire": ",".join(sorted(current))})
        self._after_change()

    def move_selected(self):
        games = self.selected_games()
        dialog = FolderPickDialog(f"Mover {len(games)} partida(s) a…", self)
        if not games or dialog.exec() != QDialog.Accepted or not dialog.selected_path():
            return
        target = dialog.selected_path()
        for game in games:
            if os.path.dirname(game["path"]) == target:
                continue
            try:
                os.replace(game["path"], unique_path(target, os.path.basename(game["path"])))
            except OSError:
                pass
        self._after_change()

    def delete_selected(self):
        games = self.selected_games()
        if not games:
            return
        if QMessageBox.question(self, "Eliminar partidas",
                                f"¿Enviar {len(games)} partida(s) a la papelera?") != QMessageBox.Yes:
            return
        for game in games:
            if is_inside_library(game["path"]):
                _trash(game["path"])
        self._after_change()

    def _after_change(self):
        self.reload()
        self.changed.emit()

    # ------------------------------------------------------------------
    # Acciones sobre carpetas
    # ------------------------------------------------------------------
    def _folder_word(self, directory):
        """Como se llama una carpeta nueva dentro de 'directory'."""
        if directory == STUDIES_DIR:
            return "libro"
        if os.path.dirname(directory) == STUDIES_DIR:
            return "capitulo"
        return "carpeta"

    def _tree_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None:
            return
        key = item.data(0, Qt.UserRole)
        if key.startswith("rep:"):
            return
        is_root = key in (GAMES_DIR, STUDIES_DIR)
        word = self._folder_word(key)
        menu = QMenu(self)
        menu.addAction(f"Nuevo {word}…" if word != "carpeta" else "Nueva carpeta…").triggered.connect(
            lambda: self.create_folder(key))
        menu.addAction("Nueva partida aqui").triggered.connect(lambda: self.new_game.emit(key))
        menu.addAction("Descargar partidas aqui…").triggered.connect(lambda: self.download_requested.emit(key))
        menu.addAction("Importar PGN aqui…").triggered.connect(lambda: self.import_requested.emit(key))
        menu.addSeparator()
        if not is_root:
            menu.addAction("Renombrar…").triggered.connect(lambda: self.rename_folder(key))
            menu.addAction("Eliminar  —  a la papelera").triggered.connect(lambda: self.delete_folder(key))
        menu.addAction("Abrir en el explorador de archivos").triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(key)))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def create_folder(self, parent_dir):
        word = self._folder_word(parent_dir)
        name, ok = QInputDialog.getText(self, f"Nuevo {word}" if word != "carpeta" else "Nueva carpeta",
                                        f"Nombre ({word} dentro de “{os.path.basename(parent_dir)}”):")
        if not ok or not name.strip():
            return
        path = os.path.join(parent_dir, sanitize_filename(name))
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "No se pudo crear", str(exc))
            return
        self.select_folder(path)
        item = self.tree.currentItem()
        if item and item.parent():
            item.parent().setExpanded(True)

    def rename_folder(self, path):
        name, ok = QInputDialog.getText(self, "Renombrar", "Nuevo nombre:", text=os.path.basename(path))
        if not ok or not name.strip():
            return
        target = os.path.join(os.path.dirname(path), sanitize_filename(name))
        try:
            os.rename(path, target)
        except OSError as exc:
            QMessageBox.warning(self, "No se pudo renombrar", str(exc))
            return
        self.current_key = target
        self._after_change()

    def delete_folder(self, path):
        count = folder_game_count(path)
        if QMessageBox.question(
                self, "Eliminar carpeta",
                f"¿Enviar “{os.path.basename(path)}” y sus {count} partida(s) a la papelera?"
        ) != QMessageBox.Yes:
            return
        if is_inside_library(path):
            _trash(path)
        self.current_key = os.path.dirname(path)
        self._after_change()


def _trash(path):
    """Manda a la papelera de reciclaje (recuperable). Si el sistema no
    tiene papelera disponible, lo mueve a ~/ChessApp/.papelera."""
    if QFile.moveToTrash(path):
        return
    fallback = os.path.join(APP_DIR, ".papelera")
    try:
        os.makedirs(fallback, exist_ok=True)
        shutil.move(path, unique_path(fallback, os.path.basename(path)))
    except OSError as exc:
        QMessageBox.warning(None, "No se pudo eliminar", f"{path}\n\n{exc}")
