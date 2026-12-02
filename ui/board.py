"""
board.py - El tablero (BoardWidget) y la barra de evaluacion (EvalBar).

BoardWidget solo DIBUJA una posicion y avisa cuando el usuario quiere
jugar algo (senal move_played). No sabe nada del arbol de jugadas: eso
lo maneja game_tab.py.

Raton:
  - clic o arrastrar con el izquierdo  -> mover pieza
  - clic derecho en una casilla        -> marcarla (circulo)
  - arrastrar con el derecho           -> flecha
    color: sin tecla = verde, Ctrl = rojo, Shift = amarillo, Alt = azul
  - rueda                              -> jugada anterior / siguiente
"""

import math

import chess
import chess.svg
from PySide6.QtCore import Qt, Signal, QPointF, QRectF, QByteArray, QSize
from PySide6.QtGui import QPainter, QColor, QPixmap, QPolygonF, QPen, QFont, QCursor
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget, QMenu, QSizePolicy

from chess_core import cp_to_win_percent, format_eval_cp
from . import theme

_piece_cache = {}


def piece_pixmap(piece, size, dpr=1.0):
    """Pixmap de una pieza (SVG vectorial -> nitido a cualquier tamano)."""
    key = (piece.symbol(), size, dpr)
    pix = _piece_cache.get(key)
    if pix is None:
        renderer = QSvgRenderer(QByteArray(chess.svg.piece(piece).encode("utf-8")))
        pix = QPixmap(int(size * dpr), int(size * dpr))
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        renderer.render(painter)
        painter.end()
        pix.setDevicePixelRatio(dpr)
        _piece_cache[key] = pix
    return pix


class BoardWidget(QWidget):
    move_played = Signal(object)        # chess.Move
    annotations_changed = Signal()
    wheel_step = Signal(int)            # -1 anterior, +1 siguiente

    def __init__(self, parent=None, interactive=True):
        super().__init__(parent)
        self.interactive = interactive
        self.board = chess.Board()
        self.last_move = None
        self.marks = []                 # se editan EN SITIO (son las listas del nodo)
        self.arrows = []
        self.engine_moves = []          # jugadas sugeridas por el motor (la 1a mas fuerte)
        self.flipped = False
        self.theme_name = "Azul"
        self.selected = None
        self.targets = []
        self.drag_from = None
        self.drag_pos = None
        self.drag_moved = False
        self.was_selected = False
        self.rdrag_from = None
        self.rdrag_pos = None
        self.rdrag_color = "green"
        self.setMinimumSize(240, 240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(False)

    # ---- API ---------------------------------------------------------
    def set_position(self, board, last_move=None, marks=None, arrows=None):
        self.board = board
        self.last_move = last_move
        self.marks = marks if marks is not None else []
        self.arrows = arrows if arrows is not None else []
        self.selected, self.targets, self.drag_from = None, [], None
        self.update()

    def set_engine_moves(self, moves):
        if moves != self.engine_moves:
            self.engine_moves = moves
            self.update()

    def flip(self):
        self.flipped = not self.flipped
        self.update()

    def sizeHint(self):
        return QSize(640, 640)

    # ---- geometria ---------------------------------------------------
    def _geometry(self):
        side = min(self.width(), self.height())
        sq = side // 8
        ox = (self.width() - sq * 8) // 2
        oy = (self.height() - sq * 8) // 2
        return sq, ox, oy

    def _square_rect(self, square):
        sq, ox, oy = self._geometry()
        f, r = chess.square_file(square), chess.square_rank(square)
        col, row = (7 - f, r) if self.flipped else (f, 7 - r)
        return QRectF(ox + col * sq, oy + row * sq, sq, sq)

    def _square_at(self, pos):
        sq, ox, oy = self._geometry()
        if sq <= 0:
            return None
        col, row = int((pos.x() - ox) // sq), int((pos.y() - oy) // sq)
        if not (0 <= col < 8 and 0 <= row < 8):
            return None
        return chess.square(7 - col, row) if self.flipped else chess.square(col, 7 - row)

    # ---- dibujo ------------------------------------------------------
    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        sq, ox, oy = self._geometry()
        light, dark, last_c, sel_c = theme.BOARD_THEMES.get(self.theme_name, theme.BOARD_THEMES["Azul"])
        dpr = self.devicePixelRatioF()

        coord_font = QFont(theme.FONT_FAMILY, max(7, int(sq * 0.13)))
        coord_font.setBold(True)
        p.setFont(coord_font)
        for square in chess.SQUARES:
            rect = self._square_rect(square)
            is_light = (chess.square_file(square) + chess.square_rank(square)) % 2 == 1
            p.fillRect(rect, QColor(light if is_light else dark))
            if self.last_move and square in (self.last_move.from_square, self.last_move.to_square):
                c = QColor(last_c); c.setAlpha(150); p.fillRect(rect, c)
            if square == self.selected:
                c = QColor(sel_c); c.setAlpha(170); p.fillRect(rect, c)
            # coordenadas dentro de las casillas del borde
            col = int(round((rect.x() - ox) / sq)); row = int(round((rect.y() - oy) / sq))
            p.setPen(QColor(dark if is_light else light))
            if row == 7:
                p.drawText(rect.adjusted(0, 0, -sq * 0.06, -sq * 0.03), Qt.AlignRight | Qt.AlignBottom,
                           chess.FILE_NAMES[chess.square_file(square)])
            if col == 0:
                p.drawText(rect.adjusted(sq * 0.06, sq * 0.03, 0, 0), Qt.AlignLeft | Qt.AlignTop,
                           str(chess.square_rank(square) + 1))

        # rey en jaque
        if self.board.is_check():
            king = self.board.king(self.board.turn)
            if king is not None:
                c = QColor(theme.DANGER); c.setAlpha(150)
                p.setBrush(c); p.setPen(Qt.NoPen)
                p.drawEllipse(self._square_rect(king).adjusted(sq * .06, sq * .06, -sq * .06, -sq * .06))

        # piezas
        for square, piece in self.board.piece_map().items():
            if square == self.drag_from and self.drag_moved:
                continue
            p.drawPixmap(self._square_rect(square).topLeft(), piece_pixmap(piece, sq, dpr))

        # marcas (circulos)
        for square, color in self.marks:
            pen = QPen(QColor(theme.ARROW_COLORS.get(color, "#3FB950")), max(2.0, sq * 0.07))
            p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawEllipse(self._square_rect(square).adjusted(sq * .06, sq * .06, -sq * .06, -sq * .06))

        # destinos legales
        p.setPen(Qt.NoPen)
        for square in self.targets:
            rect = self._square_rect(square)
            if self.board.piece_at(square):
                pen = QPen(QColor(0, 0, 0, 70), sq * 0.08)
                p.setPen(pen); p.setBrush(Qt.NoBrush)
                p.drawEllipse(rect.adjusted(sq * .05, sq * .05, -sq * .05, -sq * .05))
                p.setPen(Qt.NoPen)
            else:
                p.setBrush(QColor(0, 0, 0, 70))
                p.drawEllipse(rect.center(), sq * 0.15, sq * 0.15)

        # flechas: motor (debajo) y luego las del usuario
        user_pairs = {(a, b) for a, b, _c in self.arrows}
        for i, mv in enumerate(self.engine_moves[:3]):
            if (mv.from_square, mv.to_square) not in user_pairs:
                self._draw_arrow(p, mv.from_square, mv.to_square, theme.ENGINE_ARROW,
                                 190 if i == 0 else 90, 1.0 if i == 0 else 0.7)
        for a, b, color in self.arrows:
            self._draw_arrow(p, a, b, theme.ARROW_COLORS.get(color, "#3FB950"), 205)
        if self.rdrag_from is not None and self.rdrag_pos is not None:
            target = self._square_at(self.rdrag_pos)
            if target is not None and target != self.rdrag_from:
                self._draw_arrow(p, self.rdrag_from, target, theme.ARROW_COLORS[self.rdrag_color], 150)

        # pieza arrastrada (encima de todo)
        if self.drag_from is not None and self.drag_moved and self.drag_pos is not None:
            piece = self.board.piece_at(self.drag_from)
            if piece:
                big = int(sq * 1.12)
                p.drawPixmap(self.drag_pos - QPointF(big / 2, big / 2), piece_pixmap(piece, big, dpr))
        p.end()

    def _draw_arrow(self, p, from_sq, to_sq, color, alpha=200, scale=1.0):
        sq = self._geometry()[0]
        a, b = self._square_rect(from_sq).center(), self._square_rect(to_sq).center()
        dx, dy = b.x() - a.x(), b.y() - a.y()
        length = math.hypot(dx, dy)
        if length < 1:
            return
        ux, uy = dx / length, dy / length
        px, py = -uy, ux
        w = sq * 0.085 * scale          # medio ancho del cuerpo
        head = sq * 0.36 * scale        # largo de la punta
        hw = sq * 0.21 * scale          # medio ancho de la punta
        start = QPointF(a.x() + ux * sq * 0.28, a.y() + uy * sq * 0.28)
        neck = QPointF(b.x() - ux * head, b.y() - uy * head)
        poly = QPolygonF([
            QPointF(start.x() + px * w, start.y() + py * w), QPointF(neck.x() + px * w, neck.y() + py * w),
            QPointF(neck.x() + px * hw, neck.y() + py * hw), b,
            QPointF(neck.x() - px * hw, neck.y() - py * hw), QPointF(neck.x() - px * w, neck.y() - py * w),
            QPointF(start.x() - px * w, start.y() - py * w),
        ])
        c = QColor(color); c.setAlpha(alpha)
        p.setPen(Qt.NoPen); p.setBrush(c)
        p.drawPolygon(poly)

    # ---- raton -------------------------------------------------------
    def _select(self, square):
        self.selected = square
        self.targets = [m.to_square for m in self.board.legal_moves if m.from_square == square]

    def _try_move(self, from_sq, to_sq):
        candidates = [m for m in self.board.legal_moves
                      if m.from_square == from_sq and m.to_square == to_sq]
        if not candidates:
            return False
        move = candidates[0]
        if len(candidates) > 1:     # promocion: preguntar a que pieza
            menu = QMenu(self)
            options = [("Dama", chess.QUEEN), ("Torre", chess.ROOK),
                       ("Alfil", chess.BISHOP), ("Caballo", chess.KNIGHT)]
            actions = {menu.addAction(name): piece for name, piece in options}
            chosen = menu.exec(QCursor.pos())
            if chosen is None:
                self.selected, self.targets = None, []
                self.update()
                return True
            move = next(m for m in candidates if m.promotion == actions[chosen])
        self.selected, self.targets = None, []
        self.move_played.emit(move)
        return True

    def mousePressEvent(self, event):
        if not self.interactive:
            return
        square = self._square_at(event.position())
        if event.button() == Qt.RightButton:
            self.rdrag_from, self.rdrag_pos = square, event.position()
            mods = event.modifiers()
            self.rdrag_color = ("red" if mods & Qt.ControlModifier else
                                "yellow" if mods & Qt.ShiftModifier else
                                "blue" if mods & Qt.AltModifier else "green")
            return
        if event.button() != Qt.LeftButton or square is None:
            return
        if self.selected is not None and square in self.targets:
            self._try_move(self.selected, square)
            return
        piece = self.board.piece_at(square)
        if piece and piece.color == self.board.turn:
            self.was_selected = (square == self.selected)
            self._select(square)
            self.drag_from, self.drag_pos, self.drag_moved = square, event.position(), False
        else:
            self.selected, self.targets = None, []
        self.update()

    def mouseMoveEvent(self, event):
        if self.drag_from is not None:
            self.drag_pos = event.position()
            self.drag_moved = True
            self.update()
        elif self.rdrag_from is not None:
            self.rdrag_pos = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        square = self._square_at(event.position())
        if event.button() == Qt.RightButton and self.rdrag_from is not None:
            start, self.rdrag_from, self.rdrag_pos = self.rdrag_from, None, None
            if square is not None:
                if square == start:
                    self._toggle(self.marks, (square,), self.rdrag_color)
                else:
                    self._toggle(self.arrows, (start, square), self.rdrag_color)
                self.annotations_changed.emit()
            self.update()
            return
        if event.button() == Qt.LeftButton and self.drag_from is not None:
            start, moved = self.drag_from, self.drag_moved
            self.drag_from, self.drag_moved = None, False
            if square is not None and square != start:
                if not self._try_move(start, square) and moved:
                    self.selected, self.targets = None, []
            elif self.was_selected and not moved:
                self.selected, self.targets = None, []
            self.update()

    @staticmethod
    def _toggle(items, key, color):
        """Mismo color otra vez = borrar; otro color = cambiarlo."""
        for item in items:
            if item[:-1] == key:
                items.remove(item)
                if item[-1] == color:
                    return
                break
        items.append(key + (color,))

    def wheelEvent(self, event):
        if event.angleDelta().y() != 0:
            self.wheel_step.emit(-1 if event.angleDelta().y() > 0 else 1)


class EvalBar(QWidget):
    """Barra vertical: cuanta ventaja tienen blancas/negras."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cp = None
        self.flipped = False
        self.setFixedWidth(22)

    def set_cp(self, cp):
        if cp != self.cp:
            self.cp = cp
            self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect())
        white_share = cp_to_win_percent(self.cp) / 100 if self.cp is not None else 0.5
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2B2F38"))
        p.drawRoundedRect(rect, 5, 5)
        h = rect.height() * white_share
        white_rect = (QRectF(0, 0, rect.width(), h) if self.flipped
                      else QRectF(0, rect.height() - h, rect.width(), h))
        p.setClipRect(white_rect)
        p.setBrush(QColor("#E9EDF2"))
        p.drawRoundedRect(rect, 5, 5)
        p.setClipping(False)
        if self.cp is not None:
            font = QFont(theme.FONT_FAMILY, 7); font.setBold(True)
            p.setFont(font)
            text = format_eval_cp(abs(self.cp)).replace("+", "")
            if text.startswith("#"):
                text = "M" + text[1:]
            white_better = self.cp >= 0
            at_bottom = white_better != self.flipped
            p.setPen(QColor("#20242C") if white_better else QColor("#E9EDF2"))
            p.drawText(rect.adjusted(0, 4, 0, -4),
                       Qt.AlignHCenter | (Qt.AlignBottom if at_bottom else Qt.AlignTop), text[:4])
        p.end()
