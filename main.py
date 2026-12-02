"""
main.py - Punto de entrada de Chess Studio.

    uv add PySide6 chess        (una sola vez)
    uv run main.py
"""

import sys

try:
    from PySide6.QtWidgets import QApplication
    import chess  # noqa: F401
except ImportError as exc:
    print(f"Falta una libreria ({exc.name}). Instala las dependencias con:\n"
          "    uv add PySide6 chess\n"
          "(o: pip install PySide6 chess) y vuelve a correr el programa.")
    raise SystemExit(1)

from ui import theme
from ui.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Chess Studio")
    app.setStyle("Fusion")
    app.setStyleSheet(theme.STYLESHEET)
    window = MainWindow()
    window.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
