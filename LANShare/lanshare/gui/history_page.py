"""Transfer history log + help page."""
from __future__ import annotations

import os

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView,
                               QLabel, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)

from ..storage import HistoryStore
from ..utils import format_bytes, format_duration, open_local_path
from . import styles
from .widgets import Card

HEADERS = ["Time", "Direction", "Computer", "Name", "Files", "Size", "Duration",
           "Avg. speed", "Status"]


class HistoryPage(QWidget):
    def __init__(self, history: HistoryStore, parent=None):
        super().__init__(parent)
        self.history = history
        self._rows: list[dict] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        card = Card("Transfer history log", None)
        bar = QHBoxLayout()
        self.count = QLabel("")
        self.count.setObjectName("Muted")
        self.btn_export = QPushButton("Export CSV")
        self.btn_clear = QPushButton("Clear history")
        bar.addWidget(self.count, 1)
        bar.addWidget(self.btn_export)
        bar.addWidget(self.btn_clear)
        card.body.addLayout(bar)
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        vh = self.table.verticalHeader()
        if vh is not None:
            vh.setVisible(False)
        hh = self.table.horizontalHeader()
        if hh is not None:
            hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        card.body.addWidget(self.table, 1)
        lay.addWidget(card, 1)
        self.btn_export.clicked.connect(self._export)
        self.btn_clear.clicked.connect(self._clear)
        self.table.cellDoubleClicked.connect(self._open_row)
        self.refresh()

    def refresh(self) -> None:
        rows = list(reversed(self.history.load()))
        self._rows = rows
        self.table.setRowCount(len(rows))
        for r, h in enumerate(rows):
            sent = h.get("direction") == "send"
            ok = bool(h.get("ok"))
            status = "Completed" if ok else ("Cancelled" if h.get("cancelled")
                                             else "Failed - " + str(h.get("message", "")))
            vals = [h.get("timestamp", ""), "\u2B06 Sent" if sent else "\u2B07 Received",
                    h.get("peer", "") or "-", h.get("name", "") or "-", str(h.get("files", 0)),
                    format_bytes(h.get("bytes", 0)), format_duration(h.get("duration", 0)),
                    f"{h.get('avg_speed', 0) / 1048576:,.1f} MB/s" if h.get("avg_speed") else "-", status]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 8:
                    it.setForeground(QColor(styles.GREEN if ok else styles.RED))
                if c == 1:
                    it.setForeground(QColor(styles.BLUE if sent else styles.GREEN_DARK))
                self.table.setItem(r, c, it)
        self.count.setText(f"{len(rows)} transfer(s) recorded")

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export history", "lanshare_history.csv",
                                              "CSV files (*.csv)")
        if path:
            try:
                self.history.export_csv(path)
            except OSError as exc:
                QMessageBox.warning(self, "Export failed", str(exc))

    def _open_row(self, row: int, _col: int) -> None:
        if not hasattr(self, "_rows") or not (0 <= row < len(self._rows)):
            return
        saved = self._rows[row].get("saved_to") or []
        for path in saved:
            if os.path.exists(path):
                try:
                    open_local_path(path)
                except OSError as exc:
                    QMessageBox.information(self, "LANShare", f"Could not open: {exc}")
                return

    def _clear(self) -> None:
        if QMessageBox.question(self, "Clear history", "Delete the whole history log?") \
                == QMessageBox.StandardButton.Yes:
            self.history.clear()
            self.refresh()


HELP_HTML = f"""
<h2 style="color:{styles.NAVY}">How to use LANShare</h2>
<ol style="line-height:150%">
<li><b>Connect the LAN cable</b> between the two PCs (a normal Ethernet cable is fine).</li>
<li><b>Open LANShare</b> on both PCs. On the receiving PC the Receiver starts automatically.</li>
<li>On the sending PC, <b>browse a file, folder or text</b> (or drag &amp; drop it).</li>
<li>Pick the receiving PC from the list &ndash; it appears by itself within a few seconds.</li>
<li>Press <b>Start Transfer</b>. Watch the live speed. The files are <b>received and saved
automatically</b> in the receiver&rsquo;s save folder.</li>
</ol>
<h3 style="color:{styles.NAVY}">No IP configuration needed</h3>
<p>With a direct cable Windows gives each PC an automatic address starting with
<code>169.254.</code>. LANShare finds the other PC by broadcasting on the cable, so you never
type an IP. If discovery is blocked, type the other PC&rsquo;s IP shown on its Receiver page.</p>
<h3 style="color:{styles.NAVY}">Tips</h3>
<ul style="line-height:150%">
<li>Turn <b>Wi-Fi off</b> on both PCs when testing &ndash; then you know the cable is used.</li>
<li>If the other PC does not appear or cannot connect, click <b>Allow Firewall</b> on both PCs
(or run <code>setup_firewall.bat</code> once as Administrator on both PCs).</li>
<li><b>Compress to ZIP</b> sends fewer bytes for text, documents and source code. It does not
help with videos or photos (already compressed).</li>
<li>Files are checked with SHA-256 after arrival, so a corrupted file is reported, never
silently accepted.</li>
<li>A file that already exists is never overwritten: the new one is saved as
<code>name (1).ext</code> (change this in the Receiver page).</li>
</ul>
<h3 style="color:{styles.NAVY}">Ports used</h3>
<p>UDP <b>50505</b> (discovery) &middot; TCP <b>50506</b> (file data)</p>
"""


class HelpPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        card = Card("Help & workflow", None)
        view = QTextBrowser()
        view.setHtml(HELP_HTML)
        view.setOpenExternalLinks(True)
        card.body.addWidget(view, 1)
        lay.addWidget(card, 1)
