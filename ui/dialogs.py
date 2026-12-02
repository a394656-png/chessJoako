"""
dialogs.py - Ventanas emergentes: datos de la partida, descarga,
configuracion, editor de posicion y selector de carpeta.
"""

import os

import chess
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit, QComboBox,
                               QDialogButtonBox, QSpinBox, QDoubleSpinBox, QCheckBox, QPushButton,
                               QLabel, QFileDialog, QToolButton, QButtonGroup, QTreeWidget,
                               QTreeWidgetItem, QMessageBox)

from chess_core import GAMES_DIR, STUDIES_DIR, today_pgn_date
from . import theme
from .board import BoardWidget, piece_pixmap


def _buttons(dialog, ok_text="Aceptar"):
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    box.button(QDialogButtonBox.Ok).setText(ok_text)
    box.button(QDialogButtonBox.Ok).setObjectName("primary")
    box.button(QDialogButtonBox.Cancel).setText("Cancelar")
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


class GameDetailsDialog(QDialog):
    """Editar los datos (headers) de la partida."""

    FIELDS = [("GameName", "Titulo (opcional)"), ("White", "Blancas"), ("Black", "Negras"),
              ("WhiteElo", "Elo blancas"), ("BlackElo", "Elo negras"), ("Event", "Evento"),
              ("Date", "Fecha (AAAA.MM.DD)"), ("Opening", "Apertura")]

    def __init__(self, headers, suggested_opening="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Datos de la partida")
        self.setMinimumWidth(420)
        form = QFormLayout()
        self.edits = {}
        defaults = {"Date": today_pgn_date(), "Opening": suggested_opening}
        for key, label in self.FIELDS:
            edit = QLineEdit(str(headers.get(key) or defaults.get(key, "")))
            self.edits[key] = edit
            form.addRow(label, edit)
        self.result_box = QComboBox()
        self.result_box.addItems(["*", "1-0", "0-1", "1/2-1/2"])
        self.result_box.setCurrentText(headers.get("Result", "*"))
        form.addRow("Resultado", self.result_box)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_buttons(self, "Guardar"))

    def values(self):
        values = {key: edit.text().strip() for key, edit in self.edits.items()}
        values["Result"] = self.result_box.currentText()
        return values


class DownloadDialog(QDialog):
    def __init__(self, config, has_engine, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Descargar partidas")
        self.setMinimumWidth(400)
        self.config = config
        form = QFormLayout()
        self.site = QComboBox()
        self.site.addItems(["lichess", "chess.com"])
        self.site.setCurrentText(config.get("last_site", "lichess"))
        self.user = QLineEdit(config.get("last_user", ""))
        self.user.setPlaceholderText("nombre de usuario")
        self.count = QSpinBox()
        self.count.setRange(1, 1000)
        self.count.setValue(int(config.get("last_count", 30)))
        self.analyze = QCheckBox("Calcular precision con el motor (tarda mas)")
        self.analyze.setEnabled(has_engine)
        if not has_engine:
            self.analyze.setToolTip("Configura Stockfish primero (Archivo > Configuracion)")
        form.addRow("Sitio", self.site)
        form.addRow("Usuario", self.user)
        form.addRow("Cuantas (las mas recientes)", self.count)
        form.addRow("", self.analyze)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_buttons(self, "Descargar"))

    def accept(self):
        if not self.user.text().strip():
            self.user.setFocus()
            return
        self.config.update(last_site=self.site.currentText(), last_user=self.user.text().strip(),
                           last_count=self.count.value())
        super().accept()

    def values(self):
        return {"site": self.site.currentText(), "user": self.user.text().strip(),
                "count": self.count.value(), "analyze": self.analyze.isChecked()}


class SettingsDialog(QDialog):
    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Configuracion")
        self.setMinimumWidth(520)
        form = QFormLayout()

        self.path = QLineEdit(config.get("stockfish_path", ""))
        self.path.setPlaceholderText("Ruta a stockfish.exe")
        browse = QPushButton("Buscar…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        form.addRow("Stockfish", row)

        self.multipv = QSpinBox(); self.multipv.setRange(1, 5)
        self.multipv.setValue(int(config.get("engine_multipv", 3)))
        self.threads = QSpinBox(); self.threads.setRange(1, max(1, os.cpu_count() or 1))
        self.threads.setValue(min(int(config.get("engine_threads", 2)), self.threads.maximum()))
        self.hash = QSpinBox(); self.hash.setRange(16, 4096); self.hash.setSingleStep(64)
        self.hash.setValue(int(config.get("engine_hash", 128)))
        self.review_time = QDoubleSpinBox(); self.review_time.setRange(0.05, 5.0)
        self.review_time.setSingleStep(0.1)
        self.review_time.setValue(float(config.get("review_time", 0.4)))
        form.addRow("Lineas del motor", self.multipv)
        form.addRow("Hilos (nucleos)", self.threads)
        form.addRow("Memoria hash (MB)", self.hash)
        form.addRow("Segundos por jugada en revision", self.review_time)

        self.board_theme = QComboBox()
        self.board_theme.addItems(list(theme.BOARD_THEMES))
        self.board_theme.setCurrentText(config.get("board_theme", "Azul"))
        self.figurines = QCheckBox("Notacion con figuras (♘f3 en vez de Nf3)")
        self.figurines.setChecked(bool(config.get("figurines", True)))
        self.usernames = QLineEdit(config.get("my_usernames", ""))
        self.usernames.setPlaceholderText("tus usuarios, separados por coma")
        self.token = QLineEdit(config.get("lichess_token", ""))
        self.token.setPlaceholderText("opcional: token de lichess para el explorador")
        form.addRow("Tema del tablero", self.board_theme)
        form.addRow("", self.figurines)
        form.addRow("Mis usuarios", self.usernames)
        form.addRow("Token de lichess", self.token)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_buttons(self, "Guardar"))

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Selecciona el ejecutable de Stockfish", "",
                                              "Ejecutables (*.exe);;Todos los archivos (*)")
        if path:
            self.path.setText(path)

    def apply(self, config):
        config.update(
            stockfish_path=self.path.text().strip(), engine_multipv=self.multipv.value(),
            engine_threads=self.threads.value(), engine_hash=self.hash.value(),
            review_time=round(self.review_time.value(), 2), board_theme=self.board_theme.currentText(),
            figurines=self.figurines.isChecked(), my_usernames=self.usernames.text().strip(),
            lichess_token=self.token.text().strip())


class _SetupBoard(BoardWidget):
    """Tablero del editor: clic izquierdo pone la pieza elegida, derecho borra."""

    def __init__(self, dialog):
        super().__init__(dialog, interactive=False)
        self.dialog = dialog

    def mousePressEvent(self, event):
        square = self._square_at(event.position())
        if square is None:
            return
        piece = self.dialog.current_piece if event.button() == Qt.LeftButton else None
        if piece is not None and self.board.piece_at(square) == piece:
            piece = None
        self.board.set_piece_at(square, piece)
        self.dialog.board_edited()
        self.update()


class PositionSetupDialog(QDialog):
    """Editor de posicion: arma cualquier posicion o pega un FEN."""

    def __init__(self, board=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Posicion personalizada")
        self.current_piece = chess.Piece(chess.PAWN, chess.WHITE)
        self.board_widget = _SetupBoard(self)
        self.board_widget.board = board.copy() if board else chess.Board()
        self.board_widget.setFixedSize(440, 440)

        side = QVBoxLayout()
        group = QButtonGroup(self)
        for color in (chess.WHITE, chess.BLACK):
            row = QHBoxLayout()
            for piece_type in (chess.KING, chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN):
                piece = chess.Piece(piece_type, color)
                btn = QToolButton()
                btn.setIcon(QIcon(piece_pixmap(piece, 64)))
                btn.setIconSize(QSize(30, 30))
                btn.setCheckable(True)
                btn.clicked.connect(lambda _=False, pc=piece: setattr(self, "current_piece", pc))
                group.addButton(btn)
                row.addWidget(btn)
                if piece == self.current_piece:
                    btn.setChecked(True)
            side.addLayout(row)
        hint = QLabel("Clic izquierdo: poner pieza   ·   Clic derecho: quitar")
        hint.setObjectName("muted")
        side.addWidget(hint)

        self.turn = QComboBox()
        self.turn.addItems(["Juegan blancas", "Juegan negras"])
        self.turn.setCurrentIndex(0 if self.board_widget.board.turn == chess.WHITE else 1)
        self.turn.currentIndexChanged.connect(self.board_edited)
        side.addWidget(self.turn)
        row = QHBoxLayout()
        for text, fen in (("Posicion inicial", chess.STARTING_FEN), ("Vaciar", "8/8/8/8/8/8/8/8 w - - 0 1")):
            btn = QPushButton(text)
            btn.clicked.connect(lambda _=False, f=fen: self._load_fen(f))
            row.addWidget(btn)
        side.addLayout(row)
        side.addWidget(QLabel("FEN (puedes pegar uno):"))
        self.fen = QLineEdit()
        self.fen.editingFinished.connect(lambda: self._load_fen(self.fen.text().strip(), quiet=True))
        side.addWidget(self.fen)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        side.addWidget(self.status)
        side.addStretch(1)
        side.addWidget(_buttons(self, "Usar posicion"))

        layout = QHBoxLayout(self)
        layout.addWidget(self.board_widget)
        layout.addLayout(side)
        self.board_edited()

    def _load_fen(self, fen, quiet=False):
        try:
            board = chess.Board(fen)
        except ValueError:
            if not quiet:
                self.status.setText("FEN invalido")
            return
        self.board_widget.board = board
        self.turn.blockSignals(True)
        self.turn.setCurrentIndex(0 if board.turn == chess.WHITE else 1)
        self.turn.blockSignals(False)
        self.board_widget.update()
        self.board_edited()

    def board_edited(self, *_):
        board = self.board_widget.board
        board.turn = chess.WHITE if self.turn.currentIndex() == 0 else chess.BLACK
        board.ep_square = None
        board.set_castling_fen("KQkq")      # se quedan solo los enroques posibles
        board.castling_rights = board.clean_castling_rights()
        self.fen.setText(board.fen())
        valid = board.is_valid()
        self.status.setText("" if valid else "Posicion ilegal (revisa reyes, peones y jaques).")
        self.status.setStyleSheet(f"color: {theme.DANGER};")

    def accept(self):
        if not self.board_widget.board.is_valid():
            QMessageBox.warning(self, "Posicion ilegal", "Esa posicion no es legal; corrigela primero.")
            return
        super().accept()

    def result_board(self):
        return self.board_widget.board.copy()


class FolderPickDialog(QDialog):
    """Elegir una carpeta de la biblioteca (para mover o guardar partidas)."""

    def __init__(self, title="Elegir carpeta", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(380, 460)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        for label, base in (("Partidas", GAMES_DIR), ("Estudios", STUDIES_DIR)):
            top = QTreeWidgetItem([label])
            top.setData(0, Qt.UserRole, base)
            self.tree.addTopLevelItem(top)
            self._fill(top, base)
            top.setExpanded(True)
        self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.tree.itemDoubleClicked.connect(lambda *_: self.accept())
        layout = QVBoxLayout(self)
        layout.addWidget(self.tree)
        layout.addWidget(_buttons(self, "Elegir"))

    def _fill(self, parent_item, directory):
        try:
            names = sorted(os.listdir(directory), key=str.lower)
        except OSError:
            return
        for name in names:
            path = os.path.join(directory, name)
            if os.path.isdir(path) and not name.startswith("."):
                item = QTreeWidgetItem([name])
                item.setData(0, Qt.UserRole, path)
                parent_item.addChild(item)
                self._fill(item, path)

    def selected_path(self):
        item = self.tree.currentItem()
        return item.data(0, Qt.UserRole) if item else None
