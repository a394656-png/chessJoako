"""
main_window.py - La ventana principal: una pestana fija "Biblioteca" y
una pestana por cada partida abierta. Tambien coordina lo que es comun
a todas: configuracion, motor en vivo, descargas y analisis en bloque.
"""

import os

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction, QKeySequence, QGuiApplication
from PySide6.QtWidgets import (QMainWindow, QTabWidget, QTabBar, QFileDialog, QMessageBox, QLabel,
                               QDialog)

from chess_core import (GAMES_DIR, GameIndex, load_config, save_config, find_stockfish, ensure_dirs,
                        fetch_chesscom_games, fetch_lichess_games, save_pgn_texts, import_pgn_file,
                        read_game_file, write_game_file, analyze_mainline, build_position_index,
                        sanitize_filename)
from .engine import LiveEngine, Task, open_engine
from .library import LibraryView
from .game_tab import GameTab
from .dialogs import DownloadDialog, SettingsDialog


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        ensure_dirs()
        self.setWindowTitle("Chess Studio")
        self.resize(1440, 900)
        self.config = load_config()
        self.index = GameIndex()
        self.engine = LiveEngine(self)
        self.engine_enabled = False
        self.local_index = None             # referencia "Mis partidas" (se arma al pedirla)
        self._index_task = None
        self._bulk_task = None

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.setCentralWidget(self.tabs)

        self.library = LibraryView(self)
        self.library.open_game.connect(self.open_game)
        self.library.new_game.connect(self.new_game)
        self.library.download_requested.connect(self.download_games)
        self.library.import_requested.connect(self.import_pgn)
        self.library.analyze_requested.connect(self.bulk_analyze)
        self.library.changed.connect(self._library_changed)
        self.tabs.addTab(self.library, "Biblioteca")
        self.tabs.tabBar().setTabButton(0, QTabBar.RightSide, None)
        self.tabs.tabBar().setTabButton(0, QTabBar.LeftSide, None)

        self.task_label = QLabel("")
        self.statusBar().addPermanentWidget(self.task_label)
        self.engine.updated.connect(self._engine_updated)
        self.engine.failed.connect(self._engine_failed)
        self._build_menus()
        QTimer.singleShot(300, self._startup_checks)

    # ------------------------------------------------------------------
    def _build_menus(self):
        def add(menu, text, slot, shortcut=None):
            action = QAction(text, self)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(slot)
            menu.addAction(action)
            return action

        game = lambda method: (lambda: self._with_game(method))     # noqa: E731
        m = self.menuBar().addMenu("Archivo")
        add(m, "Nueva partida", lambda: self.new_game(self.library._current_dir()), "Ctrl+N")
        add(m, "Abrir archivo PGN…", self.open_file, "Ctrl+O")
        add(m, "Pegar PGN del portapapeles", self.paste_pgn, "Ctrl+Shift+V")
        m.addSeparator()
        add(m, "Guardar", game("save"), "Ctrl+S")
        add(m, "Datos de la partida…", game("edit_details"), "Ctrl+D")
        m.addSeparator()
        add(m, "Descargar de lichess / chess.com…",
            lambda: self.download_games(self.library._current_dir()))
        add(m, "Importar PGN a la biblioteca…", lambda: self.import_pgn(self.library._current_dir()))
        m.addSeparator()
        add(m, "Configuracion…", self.open_settings, "Ctrl+,")
        add(m, "Cerrar pestana", lambda: self.close_tab(self.tabs.currentIndex()), "Ctrl+W")
        add(m, "Salir", self.close, "Ctrl+Q")

        m = self.menuBar().addMenu("Partida")
        add(m, "Copiar PGN", game("copy_pgn"), "Ctrl+Shift+C")
        add(m, "Copiar FEN", game("copy_fen"))
        add(m, "Posicion personalizada…", self.setup_position)
        add(m, "Borrar flechas y marcas", game("clear_drawings"))
        m.addSeparator()
        add(m, "Girar tablero", game("flip"), "F")

        m = self.menuBar().addMenu("Motor")
        add(m, "Activar / desactivar motor", lambda: self.set_engine_enabled(not self.engine_enabled), "E")
        add(m, "Revision completa de la partida", game("review_full"), "Ctrl+R")

        m = self.menuBar().addMenu("Ver")
        add(m, "Biblioteca", lambda: self.tabs.setCurrentIndex(0), "Ctrl+1")
        add(m, "Buscar en la biblioteca", self._focus_search, "Ctrl+F")
        add(m, "Recargar biblioteca", self.library.reload, "F5")

    def _focus_search(self):
        self.tabs.setCurrentIndex(0)
        self.library.search.setFocus()
        self.library.search.selectAll()

    def _startup_checks(self):
        """Valida Stockfish al arrancar (antes tronaba al usarlo)."""
        configured = self.config.get("stockfish_path", "")
        found = find_stockfish(self.config)
        if found and found != configured:
            self.config["stockfish_path"] = found
            save_config(self.config)
        if not found:
            self.status("Stockfish no esta configurado: Archivo > Configuracion para elegir stockfish.exe", 12000)

    def status(self, text, msec=6000):
        self.statusBar().showMessage(text, msec)

    # ------------------------------------------------------------------
    # Pestanas
    # ------------------------------------------------------------------
    def game_tabs(self):
        return [self.tabs.widget(i) for i in range(1, self.tabs.count())]

    def current_game_tab(self):
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, GameTab) else None

    def _with_game(self, method):
        tab = self.current_game_tab()
        if tab is not None:
            getattr(tab, method)()

    def _add_tab(self, tab):
        tab.title_changed.connect(lambda t=tab: self._retitle(t))
        tab.saved.connect(lambda _path: self._library_changed(reload=True))
        index = self.tabs.addTab(tab, tab.title())
        self.tabs.setCurrentIndex(index)
        tab.setFocus()
        return tab

    def _retitle(self, tab):
        index = self.tabs.indexOf(tab)
        if index >= 0:
            self.tabs.setTabText(index, tab.title())

    def new_game(self, save_dir=None):
        return self._add_tab(GameTab(self, save_dir or GAMES_DIR))

    def open_game(self, path):
        for tab in self.game_tabs():
            if tab.path and os.path.normcase(tab.path) == os.path.normcase(path):
                self.tabs.setCurrentWidget(tab)
                return tab
        tab = GameTab(self, os.path.dirname(path))
        if not tab.load_path(path):
            tab.deleteLater()
            return None
        return self._add_tab(tab)

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir PGN", GAMES_DIR, "Partidas PGN (*.pgn);;Todos (*)")
        if path:
            self.open_game(path)

    def paste_pgn(self):
        text = QGuiApplication.clipboard().text().strip()
        tab = GameTab(self, self.library._current_dir())
        if text and tab.load_pgn_text(text):
            self._add_tab(tab)
        else:
            tab.deleteLater()
            self.status("El portapapeles no contiene un PGN valido")

    def setup_position(self):
        tab = self.current_game_tab() or self.new_game(self.library._current_dir())
        tab.setup_position()

    def close_tab(self, index):
        tab = self.tabs.widget(index)
        if not isinstance(tab, GameTab) or not tab.confirm_close():
            return
        if tab.review_task is not None:
            tab.review_task.cancel()
        self.tabs.removeTab(index)
        tab.deleteLater()

    def _tab_changed(self, _index):
        tab = self.current_game_tab()
        if tab is None:
            self.engine.stop()
        else:
            tab.engine_panel.set_enabled_state(self.engine_enabled)
            tab.request_analysis()
            tab.setFocus()

    def _library_changed(self, reload=False):
        if reload:
            self.library.reload()
        self.local_index = None             # se volvera a armar cuando se pida

    def closeEvent(self, event):
        for tab in self.game_tabs():
            self.tabs.setCurrentWidget(tab)
            if not tab.confirm_close():
                event.ignore()
                return
        self.engine.close()
        self.index.save()
        save_config(self.config)
        event.accept()

    # ------------------------------------------------------------------
    # Configuracion y motor
    # ------------------------------------------------------------------
    def open_settings(self):
        dialog = SettingsDialog(self.config, self)
        if dialog.exec() != QDialog.Accepted:
            return
        dialog.apply(self.config)
        save_config(self.config)
        for tab in self.game_tabs():
            tab.apply_config()
        self.library.reload()
        if self.engine_enabled:             # reinicia el motor con la nueva configuracion
            self.set_engine_enabled(False)
            self.set_engine_enabled(True)

    def ask_engine_path(self):
        """Pide stockfish.exe si no hay uno valido. Devuelve la ruta o ''."""
        QMessageBox.information(
            self, "Falta Stockfish",
            "Elige el ejecutable de Stockfish (stockfish.exe).\n"
            "Si no lo tienes, se descarga gratis de stockfishchess.org.")
        path, _ = QFileDialog.getOpenFileName(self, "Selecciona stockfish.exe", "",
                                              "Ejecutables (*.exe);;Todos los archivos (*)")
        if path:
            self.config["stockfish_path"] = path
            save_config(self.config)
        return path

    def set_engine_enabled(self, on):
        if on:
            path = find_stockfish(self.config) or self.ask_engine_path()
            if not path:
                on = False
            else:
                self.engine.configure(path, {k: self.config.get(k) for k in
                                             ("engine_multipv", "engine_threads", "engine_hash")})
        self.engine_enabled = bool(on)
        if not on:
            self.engine.stop()
        for tab in self.game_tabs():
            tab.on_engine_toggled(self.engine_enabled)

    def _engine_updated(self):
        tab = self.current_game_tab()
        if tab is not None and self.engine_enabled:
            tab.on_engine_update()

    def _engine_failed(self, message):
        self.set_engine_enabled(False)
        QMessageBox.warning(self, "Motor", message)

    # ------------------------------------------------------------------
    # Referencia local ("Mis partidas" en el explorador)
    # ------------------------------------------------------------------
    def ensure_local_index(self):
        if self.local_index is not None or self._index_task is not None:
            return
        paths = [g["path"] for g in self.index.list_games(GAMES_DIR)][:4000]

        def done(index):
            self._index_task = None
            self.local_index = index
            self.task_label.setText("")
            tab = self.current_game_tab()
            if tab is not None:
                tab.explorer.local_index = index
                tab.explorer.refresh()
        task = Task(lambda t: build_position_index(paths, should_stop=lambda: t.cancelled), self)
        task.finished.connect(done)
        task.failed.connect(lambda _msg: setattr(self, "_index_task", None))
        self._index_task = task
        self.task_label.setText(f"Indexando {len(paths)} partidas…")
        task.start()

    # ------------------------------------------------------------------
    # Descargar / importar / analizar en bloque
    # ------------------------------------------------------------------
    def download_games(self, target_dir):
        dialog = DownloadDialog(self.config, bool(find_stockfish(self.config)), self)
        if dialog.exec() != QDialog.Accepted:
            return
        save_config(self.config)
        opts = dialog.values()
        site, user, count = opts["site"], opts["user"], opts["count"]
        folder = os.path.join(target_dir, sanitize_filename(f"{site.replace('.', '')}_{user}"))

        def work(task):
            fetch = fetch_chesscom_games if site == "chess.com" else fetch_lichess_games
            task.report(f"Descargando partidas de {user}…")
            pgns = fetch(user, count, lambda done, total: task.report(f"Descargando {done}/{total}…"))
            if not pgns:
                raise RuntimeError(f"No se encontraron partidas del usuario '{user}'.")
            return save_pgn_texts(pgns, folder)

        def done(paths):
            self.task_label.setText("")
            self.status(f"{len(paths)} partidas guardadas en {os.path.basename(folder)}")
            self._library_changed()
            self.library.select_folder(folder)
            if opts["analyze"]:
                self.bulk_analyze(paths)

        def failed(message):
            self.task_label.setText("")
            hint = "Revisa que el usuario exista." if "404" in message else "Revisa tu conexion a internet."
            if "RuntimeError" in message:
                hint = ""
            QMessageBox.warning(self, "No se pudo descargar", f"{message}\n\n{hint}".strip())
        task = Task(work, self)
        task.progress.connect(self.task_label.setText)
        task.finished.connect(done)
        task.failed.connect(failed)
        task.start()

    def import_pgn(self, target_dir):
        path, _ = QFileDialog.getOpenFileName(self, "Importar PGN (una o muchas partidas)", "",
                                              "Partidas PGN (*.pgn);;Todos (*)")
        if not path:
            return
        name = os.path.splitext(os.path.basename(path))[0]
        try:
            texts_dir = os.path.join(target_dir, sanitize_filename(name))
            paths = import_pgn_file(path, texts_dir)
        except OSError as exc:
            QMessageBox.warning(self, "No se pudo importar", str(exc))
            return
        self.status(f"{len(paths)} partidas importadas")
        self._library_changed()
        self.library.select_folder(texts_dir)

    def bulk_analyze(self, paths):
        """Calcula la precision de varias partidas (queda guardada en cada PGN)."""
        if self._bulk_task is not None:
            self.status("Ya hay un analisis en curso")
            return
        engine_path = find_stockfish(self.config) or self.ask_engine_path()
        if not engine_path or not paths:
            return
        config = dict(self.config)
        think = min(0.2, float(config.get("review_time", 0.4)))

        def work(task):
            engine = open_engine(engine_path, config)
            analyzed = 0
            try:
                for i, path in enumerate(paths):
                    if task.cancelled:
                        break
                    loaded = read_game_file(path)
                    if loaded is None:
                        continue
                    root, headers = loaded
                    white, black, _ = analyze_mainline(
                        engine, root, think,
                        progress_cb=lambda d, t, i=i: task.report(
                            f"Analizando partida {i + 1}/{len(paths)}  (jugada {d}/{t})"),
                        should_stop=lambda: task.cancelled)
                    if white is None or black is None:
                        continue
                    headers["WhiteAccuracy"], headers["BlackAccuracy"] = f"{white:.1f}", f"{black:.1f}"
                    write_game_file(path, root, headers)
                    analyzed += 1
            finally:
                engine.quit()
            return analyzed

        def finish(message):
            self._bulk_task = None
            self.task_label.setText("")
            self.status(message)
            self.library.reload()
        task = Task(work, self)
        task.progress.connect(self.task_label.setText)
        task.finished.connect(lambda n: finish(f"Precision calculada en {n} partidas"))
        task.failed.connect(lambda msg: finish(f"Analisis interrumpido: {msg}"))
        self._bulk_task = task
        task.start()
