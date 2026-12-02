"""
engine.py - Trabajo en segundo plano: tareas (Task) y el motor en vivo.

Regla de oro de los hilos en esta app (aprendida a la mala): los hilos
de fondo NUNCA tocan la interfaz. Solo dejan datos en variables, y un
QTimer del hilo principal los lee cada ~120 ms.
"""

import os
import subprocess
import threading

import chess
import chess.engine
from PySide6.QtCore import QObject, QTimer, Signal

from chess_core import MATE_SCORE

_running_tasks = set()      # evita que Python destruya tareas en curso


class Task(QObject):
    """Corre fn(task) en un hilo. fn puede llamar task.report('texto') y
    consultar task.cancelled. Las senales se emiten en el hilo principal."""

    progress = Signal(str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn
        self._text = None
        self._done = False
        self._result = None
        self._error = None
        self.cancelled = False
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._poll)

    def start(self):
        _running_tasks.add(self)
        self._timer.start()
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def report(self, text):
        self._text = text

    def cancel(self):
        self.cancelled = True

    def _run(self):
        try:
            self._result = self._fn(self)
        except Exception as exc:                # noqa: BLE001
            self._error = f"{type(exc).__name__}: {exc}"
        self._done = True

    def _poll(self):
        if self._text is not None:
            text, self._text = self._text, None
            self.progress.emit(text)
        if self._done:
            self._timer.stop()
            _running_tasks.discard(self)
            if self.cancelled:
                return
            if self._error is not None:
                self.failed.emit(self._error)
            else:
                self.finished.emit(self._result)


def open_engine(path, config):
    """Abre Stockfish y le aplica hilos/hash de la configuracion."""
    # en Windows, que Stockfish no abra una ventana negra de consola
    extra = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    engine = chess.engine.SimpleEngine.popen_uci(path, **extra)
    try:
        engine.configure({"Threads": int(config.get("engine_threads", 2)),
                          "Hash": int(config.get("engine_hash", 128))})
    except Exception:                           # noqa: BLE001
        pass                                    # motores sin esas opciones
    return engine


class LiveEngine(QObject):
    """Analisis continuo ("infinito") de la posicion que se le pida.
    analyse(board) cambia de posicion; stop() lo pausa. Cada vez que hay
    lineas nuevas emite updated; se leen con snapshot()."""

    updated = Signal()
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = ""
        self.config = {}
        self._thread = None
        self._cond = threading.Condition()
        self._target = None         # (generacion, board) pendiente
        self._gen = 0
        self._quit_event = threading.Event()
        self._analysis = None
        self._lines = {}
        self._lines_board = None
        self._version = 0
        self._seen_version = 0
        self._error = None
        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._poll)

    def configure(self, path, config):
        """Si cambia la ruta o la configuracion, se reinicia el motor."""
        if path != self.path or config != self.config:
            self.close()
            self.path, self.config = path, dict(config)

    def analyse(self, board):
        if not self.path:
            return
        if self._thread is None or not self._thread.is_alive():
            self._quit_event = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(self._quit_event,), daemon=True)
            self._thread.start()
        with self._cond:
            self._gen += 1
            self._target = (self._gen, board.copy())
            self._cond.notify()
        self._interrupt()
        self._timer.start()

    def stop(self):
        with self._cond:
            self._gen += 1
            self._target = None
        self._interrupt()
        self._timer.stop()

    def close(self):
        self._quit_event.set()
        self.stop()
        with self._cond:
            self._cond.notify()
        self._thread = None

    def snapshot(self):
        """(board, [ {multipv, depth, cp, pv} ... ]) de lo ultimo calculado."""
        with self._cond:
            lines = [self._lines[k] for k in sorted(self._lines)]
            return self._lines_board, lines

    def _interrupt(self):
        analysis = self._analysis
        if analysis is not None:
            try:
                analysis.stop()
            except Exception:                   # noqa: BLE001
                pass

    def _run(self, quit_event):
        try:
            engine = open_engine(self.path, self.config)
        except Exception as exc:                # noqa: BLE001
            self._error = f"No se pudo iniciar el motor:\n{self.path}\n\n{exc}"
            return
        multipv = int(self.config.get("engine_multipv", 3))
        try:
            while not quit_event.is_set():
                with self._cond:
                    while self._target is None and not quit_event.is_set():
                        self._cond.wait()
                    if quit_event.is_set():
                        break
                    gen, board = self._target
                    self._target = None
                    self._lines, self._lines_board = {}, board
                if board.is_game_over():
                    continue
                try:
                    with engine.analysis(board, multipv=multipv) as analysis:
                        self._analysis = analysis
                        for info in analysis:
                            if gen != self._gen or quit_event.is_set():
                                break
                            pv, score = info.get("pv"), info.get("score")
                            if not pv or score is None:
                                continue
                            line = {"multipv": info.get("multipv", 1), "depth": info.get("depth", 0),
                                    "cp": score.white().score(mate_score=MATE_SCORE), "pv": list(pv)}
                            with self._cond:
                                if gen == self._gen:
                                    self._lines[line["multipv"]] = line
                                    self._version += 1
                except chess.engine.EngineTerminatedError as exc:
                    self._error = f"El motor se cerro inesperadamente: {exc}"
                    return
                except Exception:               # noqa: BLE001
                    pass
                finally:
                    self._analysis = None
        finally:
            try:
                engine.quit()
            except Exception:                   # noqa: BLE001
                pass

    def _poll(self):
        if self._error is not None:
            error, self._error = self._error, None
            self._timer.stop()
            self.failed.emit(error)
            return
        if self._version != self._seen_version:
            self._seen_version = self._version
            self.updated.emit()
