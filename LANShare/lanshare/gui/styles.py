"""Colours + Qt stylesheet (matches the blue / green / orange LANShare look)."""

NAVY = "#0f2a63"
BLUE = "#2b6fd6"
BLUE_DARK = "#1f55ad"
GREEN = "#1f9d55"
GREEN_DARK = "#17803f"
ORANGE = "#f5a623"
RED = "#d64545"
BG = "#eef2f9"
CARD_BORDER = "#d9e2f2"
TEXT = "#1b2540"
MUTED = "#6b7794"

QSS = f"""
* {{
    font-family: "Segoe UI", "Inter", "Noto Sans", "Helvetica Neue", Arial;
    font-size: 10.5pt;
    color: {TEXT};
}}
QMainWindow, #Root {{ background: {BG}; }}
QToolTip {{ background: {NAVY}; color: white; border: none; padding: 6px; }}

/* ---------- header / sidebar ---------- */
#Header {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {NAVY}, stop:1 #234fa8);
}}
#HeaderTitle {{ color: white; font-size: 17pt; font-weight: 800; }}
#HeaderTitle b {{ color: {ORANGE}; }}
#HeaderSub {{ color: #cfdcf7; font-size: 9.5pt; }}
#HeaderChip {{
    background: {ORANGE}; color: {NAVY}; border-radius: 12px;
    padding: 5px 12px; font-weight: 800;
}}
#Sidebar {{ background: #0b2152; }}
QPushButton#NavButton {{
    background: transparent; color: #c9d6f5; text-align: left; padding: 11px 16px; border: none;
    border-radius: 11px; font-weight: 600; font-size: 10.5pt;
}}
QPushButton#NavButton:hover {{ background: #173373; }}
QPushButton#NavButton:checked {{ background: {BLUE}; color: white; }}
#SideFoot {{ color: #7f93c7; font-size: 9pt; }}

/* ---------- cards ---------- */
QFrame#Card {{
    background: white; border: 1px solid {CARD_BORDER}; border-radius: 14px;
}}
QLabel#CardTitle {{ font-size: 12.5pt; font-weight: 800; background: transparent; }}
QLabel#Badge {{
    color: white; font-weight: 800; border-radius: 13px;
    min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px;
}}
QLabel#Muted {{ color: {MUTED}; background: transparent; }}
QLabel {{ background: transparent; }}

/* ---------- buttons ---------- */
QPushButton {{
    background: white; border: 1px solid #c5d1ea; border-radius: 10px;
    padding: 6px 14px; min-height: 20px; font-weight: 600;
}}
QPushButton:hover {{ background: #f1f5fd; border-color: {BLUE}; }}
QPushButton:disabled {{ color: #a3adc4; background: #f4f6fb; border-color: #e1e7f3; }}
QPushButton#Primary {{
    background: {BLUE}; color: white; border: none; padding: 8px 18px;
    min-height: 22px; font-size: 11pt; font-weight: 800;
}}
QPushButton#Primary:hover {{ background: {BLUE_DARK}; }}
QPushButton#Primary:disabled {{ background: #a9bde6; color: white; }}
QPushButton#PrimaryGreen {{
    background: {GREEN}; color: white; border: none; padding: 8px 18px;
    min-height: 22px; font-size: 11pt; font-weight: 800;
}}
QPushButton#PrimaryGreen:hover {{ background: {GREEN_DARK}; }}
QPushButton#PrimaryGreen:disabled {{ background: #a6d9bc; color: white; }}
QPushButton#Danger {{ background: {RED}; color: white; border: none; }}
QPushButton#Danger:hover {{ background: #b93636; }}
QPushButton#Danger:disabled {{ background: #ebb4b4; color: white; }}

/* ---------- inputs ---------- */
QLineEdit, QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget {{
    background: #fbfcff; border: 1px solid #d3dcf0; border-radius: 9px; padding: 5px 8px;
}}
QLineEdit {{ min-height: 20px; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border: 1px solid {BLUE}; }}
QListWidget {{ padding: 4px; outline: none; }}
QListWidget::item {{ padding: 7px 10px; border-radius: 7px; }}
QListWidget::item:selected {{ background: #dce8ff; color: {NAVY}; }}
QListWidget::item:hover {{ background: #eef3ff; }}
QCheckBox {{ spacing: 8px; background: transparent; padding: 2px 0; min-height: 22px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid #a9b8d8; background: white; }}
QCheckBox::indicator:checked {{ background: {BLUE}; border-color: {BLUE}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

/* ---------- progress ---------- */
QProgressBar {{
    border: none; background: #e3e9f5; border-radius: 10px; min-height: 20px;
    max-height: 20px; text-align: center; font-weight: 800; color: {NAVY};
}}
QProgressBar::chunk {{
    border-radius: 10px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {BLUE}, stop:1 #35c0e8);
}}
QProgressBar#RecvBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {GREEN}, stop:1 #6fd69a);
}}

/* ---------- tables ---------- */
QHeaderView::section {{
    background: #e8eefb; border: none; padding: 8px; font-weight: 700; color: {NAVY};
}}
QTableWidget {{ gridline-color: #e6ecf8; alternate-background-color: #f6f9ff; }}
QTableWidget::item:selected {{ background: #dce8ff; color: {NAVY}; }}

#DropArea {{
    border: 2px dashed #9db6e6; border-radius: 14px; background: #f5f8ff;
}}
#DropArea[hover="true"] {{ border-color: {BLUE}; background: #e6efff; }}
#StatTile {{ background: #f3f6fd; border-radius: 12px; border: none; }}
#StatValue {{ font-size: 13pt; font-weight: 800; color: {NAVY}; background: transparent; }}
#StatLabel {{ color: {MUTED}; font-size: 8.5pt; font-weight: 600; background: transparent; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #c3cfe8; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QStatusBar {{ background: white; border-top: 1px solid {CARD_BORDER}; color: {MUTED}; }}
QStatusBar QLabel {{ color: {MUTED}; }}
"""
