"""
panels.py - Paneles que acompanan al tablero:
  NotationView   - la notacion con variantes, comentarios y colores de revision
  EnginePanel    - lineas del motor en vivo
  ExplorerPanel  - que se juega desde esta posicion (tus partidas / lichess / maestros)
  EvalGraph      - grafica de la evaluacion a lo largo de la partida
"""

import chess
from PySide6.QtCore import Qt, Signal, QTimer, QRectF, QPointF
from PySide6.QtGui import (QTextCursor, QTextCharFormat, QTextBlockFormat, QColor, QFont,
                           QPainter, QPen, QPolygonF, QBrush)
from PySide6.QtWidgets import (QTextBrowser, QTextEdit, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QListWidget, QListWidgetItem, QComboBox, QTreeWidget,
                               QTreeWidgetItem, QStyledItemDelegate, QHeaderView)

from chess_core import (board_at_node, san_display, format_eval_cp, cp_to_win_percent,
                        mainline_nodes, fetch_opening_explorer, local_reference)
from . import theme
from .engine import Task


# ---------------------------------------------------------------------------
# Notacion
# ---------------------------------------------------------------------------

class NotationView(QTextBrowser):
    node_clicked = Signal(object)
    menu_requested = Signal(object, object)     # (nodo, posicion global)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("notation")
        self.setOpenLinks(False)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_menu)
        self.anchorClicked.connect(self._on_anchor)
        self.figurines = True
        self.show_review = True
        self._nodes = {}        # "n123" -> nodo
        self._ranges = {}       # id(nodo) -> (inicio, fin) en el documento
        self._current = None
        font = QFont(theme.FONT_FAMILY, 11)
        self.setFont(font)

    # ---- construir el documento --------------------------------------
    def render(self, root, current):
        """Reescribe toda la notacion. Llamar solo cuando el ARBOL cambia;
        para moverse por la partida basta set_current()."""
        self._nodes, self._ranges = {}, {}
        scroll = self.verticalScrollBar().value()
        self.clear()
        cur = self.textCursor()
        cur.beginEditBlock()
        self._main_block = QTextBlockFormat()
        self._main_block.setBottomMargin(3)
        self._var_block = QTextBlockFormat()
        self._var_block.setLeftMargin(16)
        self._var_block.setBottomMargin(2)
        cur.setBlockFormat(self._main_block)

        if root.comment:
            self._insert_comment(cur, root.comment)
        node, board = root, board_at_node(root)
        need_number = True
        while node.children:
            main = node.children[0]
            self._insert_move(cur, main, board, need_number, mainline=True)
            need_number = bool(main.comment)
            if len(node.children) > 1:
                for alt in node.children[1:]:
                    cur.insertBlock(self._var_block)
                    self._insert_variation(cur, alt, board.copy(), depth=1)
                cur.insertBlock(self._main_block)
                need_number = True
            board.push(main.move)
            node = main
        cur.endEditBlock()
        self.verticalScrollBar().setValue(scroll)
        self.set_current(current)

    def _fmt(self, color, bold=False, italic=False, size=None):
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        fmt.setFontWeight(QFont.DemiBold if bold else QFont.Normal)
        fmt.setFontItalic(italic)
        if size:
            fmt.setFontPointSize(size)
        return fmt

    def _insert_comment(self, cur, text):
        cur.insertText(text + " ", self._fmt(theme.COMMENT))

    def _insert_move(self, cur, node, board, need_number, mainline):
        if board.turn == chess.WHITE:
            number = f"{board.fullmove_number}."
        else:
            number = f"{board.fullmove_number}…" if need_number else ""
        base_color = theme.TEXT if mainline else theme.TEXT_MUTED
        if number:
            cur.insertText(number, self._fmt(theme.TEXT_FAINT if mainline else theme.TEXT_FAINT))
        symbol, color = node.nag, base_color
        if self.show_review and node.review:
            symbol = symbol or node.review["symbol"]
            color = theme.REVIEW_COLORS.get(node.review["key"]) or base_color
        fmt = self._fmt(color, bold=mainline)
        key = f"n{id(node)}"
        fmt.setAnchor(True)
        fmt.setAnchorHref(key)
        fmt.setFontUnderline(False)
        start = cur.position()
        cur.insertText(san_display(node.san, self.figurines) + symbol, fmt)
        self._nodes[key] = node
        self._ranges[id(node)] = (start, cur.position())
        cur.insertText(" ", self._fmt(base_color))
        if node.comment:
            self._insert_comment(cur, node.comment)

    def _insert_variation(self, cur, start_node, board, depth):
        """Imprime '( ... )' para la variante que empieza en start_node
        (board = posicion ANTES de esa jugada). Las sub-variantes van
        en la misma linea, entre sus propios parentesis."""
        paren = self._fmt(theme.TEXT_FAINT)
        cur.insertText("( " if depth == 1 else "(", paren)
        self._insert_move(cur, start_node, board, True, mainline=False)
        board.push(start_node.move)
        node, need_number = start_node, bool(start_node.comment)
        while node.children:
            main = node.children[0]
            self._insert_move(cur, main, board, need_number, mainline=False)
            need_number = bool(main.comment)
            for alt in node.children[1:]:
                self._insert_variation(cur, alt, board.copy(), depth + 1)
                need_number = True
            board.push(main.move)
            node = main
        cur.insertText(") ", paren)

    # ---- jugada actual -----------------------------------------------
    def set_current(self, node):
        self._current = node
        rng = self._ranges.get(id(node)) if node is not None else None
        if rng is None:
            self.setExtraSelections([])
            return
        cur = self.textCursor()
        cur.setPosition(rng[0])
        cur.setPosition(rng[1], QTextCursor.KeepAnchor)
        sel = QTextEdit.ExtraSelection()
        sel.cursor = cur
        sel.format.setBackground(QColor(theme.ACCENT))
        sel.format.setForeground(QColor("#0B1220"))
        self.setExtraSelections([sel])
        # desplazar lo minimo necesario para que se vea
        probe = QTextCursor(self.document())
        probe.setPosition(rng[0])
        rect = self.cursorRect(probe)
        if rect.top() < 0 or rect.bottom() > self.viewport().height():
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + rect.top() - self.viewport().height() // 2)

    def _on_anchor(self, url):
        node = self._nodes.get(url.toString())
        if node is not None:
            self.node_clicked.emit(node)

    def _on_menu(self, pos):
        node = self._nodes.get(self.anchorAt(pos))
        self.menu_requested.emit(node, self.mapToGlobal(pos))


# ---------------------------------------------------------------------------
# Motor
# ---------------------------------------------------------------------------

def pv_to_san(board, pv, figurines=True, max_moves=10):
    """Convierte una variante del motor a texto: '12. Nf3 d5 13. O-O ...'"""
    b = board.copy()
    parts = []
    for i, move in enumerate(pv[:max_moves]):
        if move not in b.legal_moves:
            break
        if b.turn == chess.WHITE:
            parts.append(f"{b.fullmove_number}.")
        elif i == 0:
            parts.append(f"{b.fullmove_number}…")
        parts.append(san_display(b.san(move), figurines))
        b.push(move)
    return " ".join(parts)


class EnginePanel(QWidget):
    toggled = Signal(bool)
    move_chosen = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        top = QHBoxLayout()
        self.toggle_btn = QPushButton("Motor")
        self.toggle_btn.setCheckable(True)
        self.toggle_btn.setToolTip("Activar/desactivar Stockfish (E)")
        self.toggle_btn.clicked.connect(self.toggled.emit)
        self.eval_label = QLabel("")
        self.eval_label.setObjectName("big")
        self.depth_label = QLabel("Motor apagado")
        self.depth_label.setObjectName("muted")
        top.addWidget(self.toggle_btn)
        top.addWidget(self.eval_label)
        top.addStretch(1)
        top.addWidget(self.depth_label)
        layout.addLayout(top)
        self.lines = QListWidget()
        self.lines.setObjectName("flat")
        self.lines.setWordWrap(True)
        self.lines.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lines.itemClicked.connect(self._on_click)
        layout.addWidget(self.lines, 1)

    def set_enabled_state(self, on):
        self.toggle_btn.setChecked(on)
        if not on:
            self.eval_label.setText("")
            self.depth_label.setText("Motor apagado")
            self.lines.clear()
        else:
            self.depth_label.setText("Pensando…")

    def show_lines(self, board, lines, figurines=True):
        self.lines.clear()
        if not lines:
            return
        self.eval_label.setText(format_eval_cp(lines[0]["cp"]))
        self.depth_label.setText(f"Profundidad {lines[0]['depth']}")
        for line in lines:
            text = f"{format_eval_cp(line['cp']):>7}    {pv_to_san(board, line['pv'], figurines)}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, line["pv"][0])
            item.setToolTip("Clic para jugar la primera jugada de esta linea")
            self.lines.addItem(item)

    def show_message(self, text):
        self.lines.clear()
        self.eval_label.setText("")
        self.depth_label.setText(text)

    def _on_click(self, item):
        move = item.data(Qt.UserRole)
        if move is not None:
            self.move_chosen.emit(move)


# ---------------------------------------------------------------------------
# Explorador / referencia
# ---------------------------------------------------------------------------

class _ResultBarDelegate(QStyledItemDelegate):
    """Dibuja la barra blancas/tablas/negras de cada jugada."""

    def paint(self, painter, option, index):
        data = index.data(Qt.UserRole)
        if not data or sum(data) == 0:
            return super().paint(painter, option, index)
        white, draws, black = data
        total = white + draws + black
        rect = QRectF(option.rect).adjusted(6, 7, -6, -7)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        font = QFont(theme.FONT_FAMILY, 8)
        painter.setFont(font)
        x = rect.x()
        parts = ((white, "#E9EDF2", "#20242C"), (draws, "#8D94A3", "#111318"), (black, "#333945", "#E7E9EE"))
        for count, bg, fg in parts:
            w = rect.width() * count / total
            seg = QRectF(x, rect.y(), w, rect.height())
            painter.fillRect(seg, QColor(bg))
            if w > 30:
                painter.setPen(QColor(fg))
                painter.drawText(seg, Qt.AlignCenter, f"{count * 100 / total:.0f}%")
            x += w
        painter.restore()


class ExplorerPanel(QWidget):
    move_chosen = Signal(object)
    SOURCES = [("Mis partidas", "local"), ("Lichess", "lichess"), ("Maestros", "masters")]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.board = None
        self.config = {}
        self.local_index = None         # lo pone game_tab cuando esta listo
        self.request_index = None       # funcion para pedir que se arme el indice
        self._cache = {}
        self._request_id = 0
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self._fetch)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        top = QHBoxLayout()
        self.source = QComboBox()
        for label, key in self.SOURCES:
            self.source.addItem(label, key)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.info = QLabel("")
        self.info.setObjectName("muted")
        top.addWidget(self.source)
        top.addWidget(self.info, 1)
        layout.addLayout(top)
        self.table = QTreeWidget()
        self.table.setObjectName("flat")
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(["Jugada", "Partidas", "Blancas / Tablas / Negras"])
        self.table.header().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 80)
        self.table.setColumnWidth(1, 90)
        self.table.setItemDelegateForColumn(2, _ResultBarDelegate(self.table))
        self.table.itemClicked.connect(self._on_click)
        layout.addWidget(self.table, 1)

    def set_config(self, config):
        self.config = config
        index = self.source.findData(config.get("explorer_source", "masters"))
        self.source.blockSignals(True)
        self.source.setCurrentIndex(max(0, index))
        self.source.blockSignals(False)

    def _source_changed(self):
        self.config["explorer_source"] = self.source.currentData()
        self.refresh()

    def set_board(self, board):
        self.board = board
        if self.isVisible():
            self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self):
        if self.board is None:
            return
        source = self.source.currentData()
        if source == "local":
            if self.local_index is None:
                self._show(None, "Indexando tus partidas…")
                if self.request_index:
                    self.request_index()
            else:
                self._show(local_reference(self.local_index, self.board), "")
            return
        if not self.config.get("lichess_token"):
            self._show(None, "Lichess ahora pide un token: Archivo > Configuracion > Token de lichess "
                             "(ver README).")
            return
        key = (source, self.board.epd())
        if key in self._cache:
            self._show(self._cache[key], "")
        else:
            self.info.setText("Consultando…")
            self._debounce.start()

    def _fetch(self):
        source = self.source.currentData()
        if source == "local" or self.board is None:
            return
        self._request_id += 1
        my_id, fen, key = self._request_id, self.board.fen(), (source, self.board.epd())
        token = self.config.get("lichess_token", "")
        task = Task(lambda _t: fetch_opening_explorer(fen, source, token), self)

        def done(data):
            self._cache[key] = data
            if my_id == self._request_id:
                self._show(data, "")

        def failed(message):
            if my_id == self._request_id:
                hint = "Sin conexion con el explorador."
                if "401" in message or "403" in message:
                    hint = "Lichess rechazo el token: revisa que este bien copiado en Configuracion."
                elif "429" in message:
                    hint = "Demasiadas consultas; espera un momento."
                self._show(None, hint)
        task.finished.connect(done)
        task.failed.connect(failed)
        task.start()

    def _show(self, data, message):
        self.table.clear()
        if data is None:
            self.info.setText(message)
            return
        total = data.get("white", 0) + data.get("draws", 0) + data.get("black", 0)
        opening = data.get("opening") or {}
        text = f"{total:,} partidas" if total else "Sin partidas desde esta posicion"
        if opening.get("name"):
            text += f"  ·  {opening.get('eco', '')} {opening['name']}"
        self.info.setText(text)
        figurines = self.config.get("figurines", True)
        for mv in data.get("moves", []):
            count = mv["white"] + mv["draws"] + mv["black"] + mv.get("extra", 0)
            item = QTreeWidgetItem([san_display(mv["san"], figurines), f"{count:,}", ""])
            item.setData(0, Qt.UserRole, mv["uci"])
            item.setData(2, Qt.UserRole, (mv["white"], mv["draws"], mv["black"]))
            item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            self.table.addTopLevelItem(item)

    def _on_click(self, item, _column):
        try:
            self.move_chosen.emit(chess.Move.from_uci(item.data(0, Qt.UserRole)))
        except (ValueError, TypeError):
            pass


# ---------------------------------------------------------------------------
# Grafica de evaluacion
# ---------------------------------------------------------------------------

class EvalGraph(QWidget):
    """Probabilidad de victoria de blancas jugada a jugada (despues de
    una Revision completa). Clic = ir a esa jugada."""

    node_clicked = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.nodes = []
        self.current = None
        self.setMinimumHeight(90)

    def set_game(self, root, current):
        self.nodes = [n for n in mainline_nodes(root)]
        self.current = current
        self.update()

    def _has_data(self):
        return any(n.review for n in self.nodes)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(10, 10, -10, -10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2B2F38"))
        p.drawRoundedRect(rect, 6, 6)
        if not self._has_data():
            p.setPen(QColor(theme.TEXT_MUTED))
            p.drawText(rect, Qt.AlignCenter,
                       "Corre una Revision completa (Ctrl+R) para ver la grafica")
            p.end()
            return
        n = len(self.nodes)
        step = rect.width() / max(1, n)
        points = [QPointF(rect.left(), rect.center().y())]
        last = 50.0
        for i, node in enumerate(self.nodes):
            if node.review:
                last = cp_to_win_percent(node.review["eval_after"])
            points.append(QPointF(rect.left() + step * (i + 1), rect.bottom() - rect.height() * last / 100))
        area = QPolygonF(points + [QPointF(points[-1].x(), rect.bottom()), QPointF(rect.left(), rect.bottom())])
        p.setClipRect(rect)
        p.setBrush(QBrush(QColor("#E9EDF2")))
        p.drawPolygon(area)
        p.setPen(QPen(QColor(theme.TEXT_FAINT), 1, Qt.DashLine))
        p.drawLine(QPointF(rect.left(), rect.center().y()), QPointF(rect.right(), rect.center().y()))
        for i, node in enumerate(self.nodes):
            color = theme.REVIEW_COLORS.get(node.review["key"]) if node.review else None
            if node.review and node.review["key"] in ("mistake", "blunder", "inaccuracy"):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(color))
                p.drawEllipse(points[i + 1], 3.5, 3.5)
            if node is self.current:
                p.setPen(QPen(QColor(theme.ACCENT), 2))
                p.drawLine(QPointF(points[i + 1].x(), rect.top()), QPointF(points[i + 1].x(), rect.bottom()))
        p.end()

    def mousePressEvent(self, event):
        if not self.nodes:
            return
        rect = self.rect().adjusted(10, 10, -10, -10)
        step = rect.width() / max(1, len(self.nodes))
        index = int(round((event.position().x() - rect.left()) / step)) - 1
        index = max(0, min(len(self.nodes) - 1, index))
        self.node_clicked.emit(self.nodes[index])
