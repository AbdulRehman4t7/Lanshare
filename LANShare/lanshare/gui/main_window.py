"""Main window: header, sidebar navigation, pages, status bar."""
from __future__ import annotations

import sys

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel,
                               QMainWindow, QMessageBox, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from ..config import APP_NAME, VERSION
from ..discovery import Discovery
from ..netutil import describe_link
from ..storage import HistoryStore, Settings
from . import styles
from .history_page import HelpPage, HistoryPage
from .receiver_page import ReceiverPage
from .sender_page import SenderPage
from .widgets import app_icon, make_pixmap, wrap_scroll


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings | None = None, history: HistoryStore | None = None,
                 start_page: int = 0):
        super().__init__()
        self.settings = settings or Settings()
        self.history = history or HistoryStore()
        self.setWindowTitle(f"{APP_NAME} - LAN-Based File Transfer")
        self.setWindowIcon(app_icon())
        self.resize(1120, 680)
        self.setMinimumSize(900, 560)

        self.discovery = Discovery(self.settings["device_name"])
        self.discovery.start_listening()

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._header())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._sidebar())
        self.stack = QStackedWidget()
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(14, 12, 14, 10)
        hl.addWidget(self.stack)
        body.addWidget(holder, 1)
        outer.addLayout(body, 1)

        self.sender = SenderPage(self.settings, self.history, self.discovery)
        self.receiver = ReceiverPage(self.settings, self.history, self.discovery)
        self.history_page = HistoryPage(self.history)
        self.help_page = HelpPage()
        for page in (wrap_scroll(self.sender), wrap_scroll(self.receiver),
                     self.history_page, self.help_page):
            self.stack.addWidget(page)
        self.sender.transfer_recorded.connect(self.history_page.refresh)
        self.receiver.transfer_recorded.connect(self.history_page.refresh)
        self.receiver.listening_changed.connect(self._update_status)

        self.link_label = QLabel()
        self.rx_label = QLabel()
        self.statusBar().addWidget(self.link_label, 1)
        self.statusBar().addPermanentWidget(self.rx_label)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_status)
        self.timer.start(3000)

        self.nav_buttons[start_page].setChecked(True)
        self.stack.setCurrentIndex(start_page)
        if self.settings["start_receiver_on_launch"]:
            self.receiver.toggle()
        self._update_status()

    # -------------------------------------------------------------- pieces
    def _header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(68)
        lay = QHBoxLayout(header)
        lay.setContentsMargins(18, 6, 18, 6)
        logo = QLabel()
        logo.setPixmap(make_pixmap(48))
        lay.addWidget(logo)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        t = QLabel("LAN<b>Share</b>  |  LAN-Based File Transfer Software")
        t.setObjectName("HeaderTitle")
        t.setTextFormat(Qt.TextFormat.RichText)
        s = QLabel("File, Folder & Data Transfer  -  no USB drive, no internet")
        s.setObjectName("HeaderSub")
        titles.addStretch(1)
        titles.addWidget(t)
        titles.addWidget(s)
        titles.addStretch(1)
        lay.addLayout(titles, 1)
        chip = QLabel("Build \u00B7 Connect \u00B7 Send")
        chip.setObjectName("HeaderChip")
        lay.addWidget(chip)
        return header

    def _sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(186)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(12, 18, 12, 14)
        lay.setSpacing(6)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        labels = ["\U0001F4E4   Sender", "\U0001F4E5   Receiver", "\U0001F551   History",
                  "\u2753   Help"]
        for i, text in enumerate(labels):
            b = QPushButton(text)
            b.setObjectName("NavButton")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, idx=i: self.stack.setCurrentIndex(idx))
            self.nav_group.addButton(b, i)
            self.nav_buttons.append(b)
            lay.addWidget(b)
        lay.addStretch(1)
        foot = QLabel(f"{APP_NAME} v{VERSION}\nPeer-to-peer \u00B7 Offline")
        foot.setObjectName("SideFoot")
        lay.addWidget(foot)
        return side

    def _update_status(self, *_):
        self.link_label.setText("  " + describe_link())
        if self.receiver.server.running:
            self.rx_label.setText("Receiver: listening  ")
        else:
            self.rx_label.setText("Receiver: stopped  ")

    # --------------------------------------------------------------- close
    def closeEvent(self, event):
        if self.sender.busy:
            ans = QMessageBox.question(self, "Transfer in progress",
                                       "A transfer is still running. Cancel it and quit?")
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.timer.stop()
        self.sender.shutdown()
        self.receiver.shutdown()
        self.discovery.stop()
        event.accept()


def run_gui(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(app_icon())
    app.setStyleSheet(styles.QSS)
    start = 1 if "--receiver" in argv else 0
    win = MainWindow(start_page=start)
    win.show()
    return app.exec()
