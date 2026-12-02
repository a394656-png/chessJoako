"""
theme.py - Colores, temas de tablero y hoja de estilos (QSS) de toda la
app. Cambiar el aspecto general = editar solo este archivo.
"""

BG = "#111318"            # fondo de la ventana
SURFACE = "#191C23"       # paneles
SURFACE_ALT = "#21252E"   # campos, filas alternas, botones
BORDER = "#2C313C"
HOVER = "#2A2F3A"

TEXT = "#E7E9EE"
TEXT_MUTED = "#8D94A3"
TEXT_FAINT = "#5D6472"

ACCENT = "#5AA2FF"
ACCENT_HOVER = "#7AB5FF"
ACCENT_DIM = "#1F3A5F"    # seleccion / jugada actual

SUCCESS = "#4CC38A"
WARNING = "#E5C453"
ORANGE = "#F2994A"
DANGER = "#F2555A"
COMMENT = "#7FC9A0"

# color por clasificacion de jugada (clave "key" de chess_core.classify_drop)
REVIEW_COLORS = {"best": None, "good": None, "inaccuracy": WARNING,
                 "mistake": ORANGE, "blunder": DANGER}

FONT_FAMILY = "Segoe UI"
MONO_FAMILY = "Consolas"

# nombre -> (casilla clara, casilla oscura, ultima jugada, seleccion)
BOARD_THEMES = {
    "Azul": ("#E9EDF2", "#7A93B8", "#F4D35E", "#9CD67C"),
    "Verde": ("#EEEED2", "#769656", "#F6F669", "#BBCB44"),
    "Madera": ("#F0D9B5", "#B58863", "#F7EC74", "#D6C651"),
    "Gris": ("#DEE1E6", "#8B93A1", "#F4D35E", "#9CD67C"),
    "Noche": ("#B8C0D0", "#56627A", "#E8C15A", "#86C56E"),
}

ARROW_COLORS = {"green": "#3FB950", "red": "#F2555A", "yellow": "#E5B93A", "blue": "#4C9AFF"}
ENGINE_ARROW = "#5AA2FF"

STYLESHEET = f"""
* {{ font-family: "{FONT_FAMILY}", "DejaVu Sans", sans-serif; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget#panel, QFrame#panel {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; }}
QLabel {{ background: transparent; }}
QLabel#muted {{ color: {TEXT_MUTED}; }}
QLabel#section {{ color: {TEXT_MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}
QLabel#title {{ font-size: 15px; font-weight: 600; }}
QLabel#big {{ font-size: 20px; font-weight: 700; }}

QMenuBar {{ background: {BG}; border-bottom: 1px solid {BORDER}; padding: 2px 6px; }}
QMenuBar::item {{ padding: 5px 10px; border-radius: 6px; background: transparent; }}
QMenuBar::item:selected {{ background: {HOVER}; }}
QMenu {{ background: {SURFACE_ALT}; border: 1px solid {BORDER}; border-radius: 8px; padding: 5px; }}
QMenu::item {{ padding: 6px 26px 6px 14px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT_DIM}; }}
QMenu::item:disabled {{ color: {TEXT_FAINT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}

QPushButton, QToolButton {{ background: {SURFACE_ALT}; border: 1px solid {BORDER};
    border-radius: 7px; padding: 6px 12px; }}
QPushButton:hover, QToolButton:hover {{ background: {HOVER}; border-color: #3A4150; }}
QPushButton:pressed, QToolButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: {TEXT_FAINT}; }}
QPushButton:checked, QToolButton:checked {{ background: {ACCENT_DIM}; border-color: {ACCENT}; color: #FFFFFF; }}
QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: #0B1220; font-weight: 600; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#flat, QToolButton#flat {{ background: transparent; border: none; padding: 5px 8px; }}
QPushButton#flat:hover, QToolButton#flat:hover {{ background: {HOVER}; }}
QToolButton#nav {{ font-size: 15px; padding: 5px 14px; }}

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {SURFACE_ALT}; border: 1px solid {BORDER}; border-radius: 7px;
    padding: 5px 8px; selection-background-color: {ACCENT_DIM}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {SURFACE_ALT}; border: 1px solid {BORDER};
    selection-background-color: {ACCENT_DIM}; outline: none; }}
QCheckBox {{ spacing: 8px; background: transparent; }}

QTextBrowser#notation {{ background: {SURFACE}; border: none; padding: 6px; }}
QPlainTextEdit#comment {{ background: {SURFACE}; border: none; border-top: 1px solid {BORDER};
    border-radius: 0px; color: {COMMENT}; }}

QTreeWidget, QTableView, QListWidget {{ background: {SURFACE}; alternate-background-color: #1C2028;
    border: 1px solid {BORDER}; border-radius: 10px; outline: none; gridline-color: transparent; }}
QTreeWidget#flat, QListWidget#flat {{ border: none; border-radius: 0px; background: transparent; }}
QTreeWidget::item, QListWidget::item {{ padding: 5px 4px; border-radius: 5px; }}
QTableView::item {{ padding: 2px 4px; border: none; }}
QTreeWidget::item:hover, QListWidget::item:hover, QTableView::item:hover {{ background: {HOVER}; }}
QTreeWidget::item:selected, QListWidget::item:selected, QTableView::item:selected {{
    background: {ACCENT_DIM}; color: #FFFFFF; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: {SURFACE}; color: {TEXT_MUTED}; border: none;
    border-bottom: 1px solid {BORDER}; padding: 7px 8px; font-size: 11px; font-weight: 600; }}
QTableCornerButton::section {{ background: {SURFACE}; border: none; }}

QTabWidget::pane {{ border: none; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: transparent; color: {TEXT_MUTED}; padding: 8px 14px;
    border: none; border-bottom: 2px solid transparent; margin-right: 2px; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::close-button {{ subcontrol-position: right; }}

QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 8px; }}
QSplitter::handle:vertical {{ height: 8px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #3A4150; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #3A4150; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QStatusBar {{ background: {BG}; color: {TEXT_MUTED}; border-top: 1px solid {BORDER}; }}
QStatusBar QLabel {{ color: {TEXT_MUTED}; }}
QToolTip {{ background: {SURFACE_ALT}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px 6px; }}
QProgressBar {{ background: {SURFACE_ALT}; border: none; border-radius: 4px; height: 8px; text-align: center; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
"""
