"""Sender App: choose file / folder / data, pick a PC, start the transfer."""
from __future__ import annotations

import os
import threading
from datetime import datetime

from PySide6.QtCore import QThread, QTimer, Signal, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox,
                               QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from ..config import TRANSFER_PORT
from ..discovery import Discovery
from ..netutil import firewall_rules_ok, install_firewall_rules_elevated
from ..protocol import TransferCancelled, TransferError
from ..storage import HistoryStore, Settings
from ..transfer import (TransferResult, dedupe_toplevel, probe_receiver,
                        scan_path, send_transfer, text_item)
from ..utils import format_bytes, format_duration, format_speed
from . import styles
from .widgets import Card, DropArea, TransferPanel


# ------------------------------------------------------------------ workers
class ScanWorker(QThread):
    done = Signal(int, object, object)      # entry id, items, skipped
    failed = Signal(int, str)

    def __init__(self, entry_id: int, path: str):
        super().__init__()
        self.entry_id, self.path = entry_id, path
        self.cancel = threading.Event()

    def run(self):
        try:
            items, skipped = scan_path(self.path, self.cancel)
            self.done.emit(self.entry_id, items, skipped)
        except TransferCancelled:
            pass
        except Exception as exc:
            self.failed.emit(self.entry_id, str(exc))


class SendWorker(QThread):
    progress = Signal(object)
    finished_ok = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, host, port, items, sender_name, compress):
        super().__init__()
        self.args = (host, port, items)
        self.sender_name, self.compress = sender_name, compress
        self.cancel = threading.Event()

    def run(self):
        host, port, items = self.args
        try:
            res = send_transfer(host, port, items, sender_name=self.sender_name,
                                compress=self.compress, cancel=self.cancel,
                                on_progress=self.progress.emit)
            self.finished_ok.emit(res)
        except TransferCancelled:
            self.cancelled.emit()
        except TransferError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # never let a thread die silently
            self.failed.emit(f"Unexpected error: {exc}")


class ProbeWorker(QThread):
    done = Signal(bool, str)

    def __init__(self, host: str, port: int):
        super().__init__()
        self.host, self.port = host, port

    def run(self):
        ok, msg = probe_receiver(self.host, self.port)
        self.done.emit(ok, msg)


# ------------------------------------------------------------- text dialog
class TextDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Send text / data")
        self.resize(520, 340)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Type or paste the text you want to send. The receiver "
                             "gets it on screen and as a .txt file:"))
        self.edit = QPlainTextEdit()
        lay.addWidget(self.edit)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def text(self) -> str:
        return self.edit.toPlainText()


# --------------------------------------------------------------- the page
class SenderPage(QWidget):
    transfer_recorded = Signal()

    def __init__(self, settings: Settings, history: HistoryStore, discovery: Discovery,
                 parent=None):
        super().__init__(parent)
        self.settings, self.history, self.discovery = settings, history, discovery
        self.entries: list[dict] = []
        self._next_id = 1
        self._scanners: dict[int, ScanWorker] = {}
        self.worker: SendWorker | None = None
        self._probe_worker: ProbeWorker | None = None
        self._selected_peer: tuple[str, int] | None = None
        self._last_target: str = ""
        self._refresh_ticks = 0

        root = QHBoxLayout(self)
        root.setContentsMargins(2, 2, 6, 2)
        root.setSpacing(12)

        # ================= left column: what + who ===========================
        left = QVBoxLayout()
        left.setSpacing(8)

        c1 = Card("Choose what to send", "1", styles.BLUE)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_files = QPushButton("\U0001F4C4  Add Files")
        self.btn_folder = QPushButton("\U0001F4C1  Add Folder")
        self.btn_text = QPushButton("\u270D\uFE0F  Text / Data")
        for b in (self.btn_files, self.btn_folder, self.btn_text):
            b.setMinimumHeight(30)
            btns.addWidget(b)
        c1.body.addLayout(btns)
        self.drop = DropArea("Drag & drop files or folders here")
        c1.body.addWidget(self.drop)
        self.list = QListWidget()
        self.list.setMinimumHeight(56)
        self.list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        c1.body.addWidget(self.list, 1)
        self.summary = QLabel("Nothing selected yet")
        self.summary.setStyleSheet("font-weight:700;")
        self.summary.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        c1.body.addWidget(self.summary)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_remove = QPushButton("Remove selected")
        self.btn_clear = QPushButton("Clear all")
        for b in (self.btn_remove, self.btn_clear):
            b.setMinimumHeight(28)
        row.addWidget(self.btn_remove)
        row.addWidget(self.btn_clear)
        row.addStretch(1)
        c1.body.addLayout(row)
        left.addWidget(c1, 1)

        c2 = Card("Select the receiving PC", "2", styles.BLUE)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.peer_hint = QLabel("Searching the LAN cable for LANShare receivers ...")
        self.peer_hint.setObjectName("Muted")
        self.peer_hint.setWordWrap(True)
        self.btn_firewall = QPushButton("Allow Firewall")
        self.btn_firewall.setMinimumHeight(28)
        self.btn_firewall.setToolTip("Open Windows Firewall ports UDP 50505 & TCP 50506 on this PC")
        self.btn_firewall.setVisible(firewall_rules_ok() is False)
        self.btn_refresh = QPushButton("\u21BB  Refresh")
        self.btn_refresh.setMinimumHeight(28)
        top.addWidget(self.peer_hint, 1)
        top.addWidget(self.btn_firewall)
        top.addWidget(self.btn_refresh)
        c2.body.addLayout(top)
        self.peers = QListWidget()
        self.peers.setMinimumHeight(52)
        self.peers.setMaximumHeight(68)
        c2.body.addWidget(self.peers)
        man = QHBoxLayout()
        man.setSpacing(6)
        man.addWidget(QLabel("IP / PC:"))
        self.manual = QLineEdit(settings["last_manual_ip"])
        self.manual.setPlaceholderText("optional - e.g. 169.254.10.5")
        self.manual.setMinimumHeight(30)
        self.port = QLineEdit(str(TRANSFER_PORT))
        self.port.setFixedWidth(68)
        self.port.setMinimumHeight(30)
        self.btn_test = QPushButton("Test")
        self.btn_test.setMinimumHeight(30)
        self.btn_test.setToolTip("Test if LANShare Receiver is reachable at this IP & Port")
        man.addWidget(self.manual, 1)
        man.addWidget(QLabel("Port"))
        man.addWidget(self.port)
        man.addWidget(self.btn_test)
        c2.body.addLayout(man)
        left.addWidget(c2)
        root.addLayout(left, 5)

        # ================= right column: transfer ============================
        right = QVBoxLayout()
        right.setSpacing(8)
        c3 = Card("Start direct transfer", "3", styles.GREEN)
        self.compress = QCheckBox("Compress folder to ZIP before sending")
        self.compress.setChecked(bool(settings["compress_default"]))
        self.compress.setMinimumHeight(22)
        self.compress.setToolTip("Bonus feature: packs everything into one ZIP, sends it, and "
                                 "the receiver extracts it automatically.\nSends fewer bytes for "
                                 "text, documents and code; no benefit for videos, photos or "
                                 "other already-compressed files.")
        c3.body.addWidget(self.compress)
        act = QHBoxLayout()
        act.setSpacing(8)
        self.btn_start = QPushButton("\u25B6  Start Transfer")
        self.btn_start.setObjectName("Primary")
        self.btn_start.setMinimumHeight(36)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("Danger")
        self.btn_cancel.setMinimumHeight(36)
        self.btn_cancel.setEnabled(False)
        act.addWidget(self.btn_start, 1)
        act.addWidget(self.btn_cancel)
        c3.body.addLayout(act)
        self.panel = TransferPanel()
        c3.body.addWidget(self.panel)
        right.addWidget(c3)

        c4 = Card("Activity log", None)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(60)
        self.log.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.log.setMaximumBlockCount(500)
        c4.body.addWidget(self.log)
        right.addWidget(c4, 1)
        root.addLayout(right, 6)

        # ---- wiring --------------------------------------------------------
        self.btn_files.clicked.connect(self._pick_files)
        self.btn_folder.clicked.connect(self._pick_folder)
        self.btn_text.clicked.connect(self._add_text)
        self.drop.pathsDropped.connect(self.add_paths)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear.clicked.connect(self._clear)
        self.btn_refresh.clicked.connect(self._manual_refresh)
        self.btn_firewall.clicked.connect(self._allow_firewall)
        self.btn_test.clicked.connect(self._test_connection)
        self.peers.currentItemChanged.connect(self._peer_chosen)
        self.btn_start.clicked.connect(self._start)
        self.btn_cancel.clicked.connect(self._cancel)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_peers)
        self.timer.start(1000)
        self._refresh_peers()

    # ------------------------------------------------------------- helpers
    def _log(self, text: str) -> None:
        self.log.appendPlainText(f"[{datetime.now().strftime('%H:%M:%S')}] {text}")

    @property
    def busy(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    def _set_controls(self, sending: bool) -> None:
        for w in (self.btn_files, self.btn_folder, self.btn_text, self.btn_remove,
                  self.btn_clear, self.manual, self.port, self.peers, self.compress,
                  self.drop, self.btn_start, self.btn_test, self.btn_refresh):
            w.setEnabled(not sending)
        self.btn_cancel.setEnabled(sending)

    # ----------------------------------------------------------- selection
    def _pick_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose files to send")
        if paths:
            self.add_paths(paths)

    def _pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a folder to send")
        if path:
            self.add_paths([path])

    def _add_text(self):
        dlg = TextDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.text().strip():
            text = dlg.text()
            item = text_item(text)
            self._add_entry({"kind": "text", "path": "", "items": [item],
                             "label": f"\u270D\uFE0F  Text message ({len(text)} characters)",
                             "size": item.size, "files": 1})

    def add_paths(self, paths: list[str]):
        for path in paths:
            path = os.path.abspath(path)
            if any(e["path"] == path for e in self.entries):
                continue
            if not os.path.exists(path):
                self._log(f"Not found: {path}")
                continue
            icon = "\U0001F4C1" if os.path.isdir(path) else "\U0001F4C4"
            entry = self._add_entry({"kind": "folder" if os.path.isdir(path) else "file",
                                     "path": path, "items": None,
                                     "label": f"{icon}  {os.path.basename(path) or path}   "
                                              f"-  scanning ...",
                                     "size": 0, "files": 0})
            w = ScanWorker(entry["id"], path)
            w.done.connect(self._scan_done)
            w.failed.connect(self._scan_failed)
            self._scanners[entry["id"]] = w
            w.start()

    def _add_entry(self, entry: dict) -> dict:
        entry["id"] = self._next_id
        self._next_id += 1
        self.entries.append(entry)
        it = QListWidgetItem(entry["label"])
        it.setData(Qt.ItemDataRole.UserRole, entry["id"])
        it.setToolTip(entry["path"] or "Text message")
        self.list.addItem(it)
        self._update_summary()
        return entry

    def _find(self, entry_id: int):
        for i, e in enumerate(self.entries):
            if e["id"] == entry_id:
                return i, e
        return -1, None

    def _scan_done(self, entry_id: int, items, skipped):
        idx, e = self._find(entry_id)
        self._scanners.pop(entry_id, None)
        if e is None:
            return
        files = [i for i in items if i.kind == "file"]
        e["items"], e["size"], e["files"] = items, sum(i.size for i in files), len(files)
        icon = "\U0001F4C1" if e["kind"] == "folder" else "\U0001F4C4"
        extra = f"{len(files)} files, " if e["kind"] == "folder" else ""
        e["label"] = f"{icon}  {os.path.basename(e['path']) or e['path']}   -  {extra}{format_bytes(e['size'])}"
        item_widget = self.list.item(idx)
        if item_widget is not None:
            item_widget.setText(e["label"])
        for s in skipped[:5]:
            self._log(f"Skipped (unreadable): {s}")
        if len(skipped) > 5:
            self._log(f"... and {len(skipped) - 5} more unreadable items skipped")
        self._update_summary()

    def _scan_failed(self, entry_id: int, msg: str):
        idx, e = self._find(entry_id)
        self._scanners.pop(entry_id, None)
        if e is not None:
            self.list.takeItem(idx)
            self.entries.pop(idx)
        self._log(f"Cannot add: {msg}")
        self._update_summary()

    def _remove_selected(self):
        ids = {i.data(Qt.ItemDataRole.UserRole) for i in self.list.selectedItems()}
        for eid in ids:
            w = self._scanners.pop(eid, None)
            if w:
                w.cancel.set()
            idx, _ = self._find(eid)
            if idx >= 0:
                self.list.takeItem(idx)
                self.entries.pop(idx)
        self._update_summary()

    def _clear(self):
        for w in self._scanners.values():
            w.cancel.set()
        self._scanners.clear()
        self.entries.clear()
        self.list.clear()
        self._update_summary()

    def _update_summary(self):
        if not self.entries:
            self.summary.setText("Nothing selected yet")
            return
        files = sum(e["files"] for e in self.entries)
        size = sum(e["size"] for e in self.entries)
        scanning = any(e["items"] is None for e in self.entries)
        self.summary.setText(f"{len(self.entries)} item(s)  |  {files} file(s)  |  "
                             f"{format_bytes(size)}" + ("  (scanning ...)" if scanning else ""))

    # --------------------------------------------------------------- peers
    def _manual_refresh(self):
        self.discovery.probe_now()
        self._refresh_peers()

    def _refresh_peers(self):
        if self.busy:
            return
        self._refresh_ticks += 1
        peers = self.discovery.peers()
        remote_peers = [p for p in peers if not p.is_local]
        if not remote_peers and self._refresh_ticks % 4 == 0:
            self.discovery.probe_now()

        current = self._selected_peer
        matched_current = False
        self.peers.blockSignals(True)
        self.peers.clear()
        for p in peers:
            icon = "\U0001F4BB" if p.is_local else "\U0001F5A5\uFE0F"
            it = QListWidgetItem(f"{icon}  {p.label}")
            it.setData(Qt.ItemDataRole.UserRole, (p.ip, p.port))
            if p.is_local:
                it.setForeground(QColor(styles.MUTED))
            self.peers.addItem(it)
            if current and current == (p.ip, p.port):
                self.peers.setCurrentItem(it)
                matched_current = True
        if current and not matched_current:
            self._selected_peer = None
            current = None
        if not current and len(remote_peers) == 1:
            target = (remote_peers[0].ip, remote_peers[0].port)
            for row in range(self.peers.count()):
                row_item = self.peers.item(row)
                if row_item is not None and row_item.data(Qt.ItemDataRole.UserRole) == target:
                    self.peers.setCurrentRow(row)
                    self._selected_peer = target
                    break
        self.peers.blockSignals(False)
        if self.discovery.listen_error:
            self.peer_hint.setText(self.discovery.listen_error + " - type the IP manually.")
        elif remote_peers:
            self.peer_hint.setText(f"{len(remote_peers)} remote receiver(s) found - select one:")
        elif peers:
            self.peer_hint.setText("Only this PC is visible so far. Waiting for the other PC "
                                   "(or type its IP below)...")
        else:
            self.peer_hint.setText("No receiver found yet. Connect the LAN cable and open "
                                   "LANShare on the other PC.")

    def _peer_chosen(self, cur, _prev):
        if cur is not None:
            self._selected_peer = cur.data(Qt.ItemDataRole.UserRole)
            self.manual.clear()

    def _allow_firewall(self):
        ok, msg = install_firewall_rules_elevated()
        self._log(msg)
        QMessageBox.information(self, "Windows Firewall", msg)
        if ok:
            QTimer.singleShot(2500, lambda: self.btn_firewall.setVisible(firewall_rules_ok() is False))

    def _test_connection(self):
        if self._probe_worker is not None and self._probe_worker.isRunning():
            return
        try:
            host, port = self._target()
        except TransferError as exc:
            QMessageBox.information(self, "LANShare", str(exc))
            return
        self.btn_test.setEnabled(False)
        self.btn_test.setText("Testing...")
        self._log(f"Testing connection to {host}:{port} ...")
        self._probe_worker = ProbeWorker(host, port)
        self._probe_worker.done.connect(self._probe_done)
        self._probe_worker.start()

    def _probe_done(self, ok: bool, msg: str):
        self.btn_test.setEnabled(True)
        self.btn_test.setText("Test")
        self._log(("OK: " if ok else "Connection test failed: ") + msg.splitlines()[0])
        if ok:
            QMessageBox.information(self, "Connection Test", msg)
        else:
            QMessageBox.warning(self, "Connection Test", msg)

    # ------------------------------------------------------------ transfer
    def _target(self):
        typed = self.manual.text().strip()
        try:
            port = int(self.port.text().strip() or TRANSFER_PORT)
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            raise TransferError("Port must be a number between 1 and 65535.")
        if typed:
            return typed, port
        if self._selected_peer:
            return self._selected_peer[0], self._selected_peer[1]
        raise TransferError("Select the receiving PC from the list (or type its IP address).")

    def _start(self):
        if self.busy:
            return
        try:
            if not self.entries:
                raise TransferError("Add at least one file, folder or text first.")
            if any(e["items"] is None for e in self.entries):
                raise TransferError("Still scanning the selection - please wait a moment.")
            host, port = self._target()
        except TransferError as exc:
            QMessageBox.information(self, "LANShare", str(exc))
            return
        items = dedupe_toplevel([e["items"] for e in self.entries])
        if self.manual.text().strip():
            self.settings["last_manual_ip"] = self.manual.text().strip()
        self._last_target = f"{host}:{port}"
        self.panel.reset("Starting ...")
        self._log(f"Sending {sum(e['files'] for e in self.entries)} file(s) to {host}:{port}")
        self.worker = SendWorker(host, port, items, self.settings["device_name"],
                                 self.compress.isChecked())
        self.worker.progress.connect(self.panel.set_progress)
        self.worker.finished_ok.connect(self._finished)
        self.worker.failed.connect(self._failed)
        self.worker.cancelled.connect(self._cancelled)
        self._set_controls(True)
        self.worker.start()

    def _cancel(self):
        if self.worker:
            self.btn_cancel.setEnabled(False)
            self.panel.status.setText("Cancelling ...")
            self.worker.cancel.set()

    def _end(self):
        self._set_controls(False)

    def _finished(self, res: TransferResult):
        self._end()
        self.history.add(res)
        self.transfer_recorded.emit()
        text = (f"Sent {format_bytes(res.bytes)} in {format_duration(res.duration)} "
                f"- {format_speed(res.avg_speed)}")
        self.panel.finish(text if res.ok else res.message, res.ok)
        self._log(text if res.ok else f"Finished with errors: {res.message} {res.failed}")

    def _failed(self, msg: str):
        self._end()
        self.panel.finish("Failed: " + msg, False)
        self._log("FAILED: " + msg)
        self.history.add(TransferResult("send", False, getattr(self, "_last_target", ""), "",
                                        message=msg))
        self.transfer_recorded.emit()
        QMessageBox.warning(self, "Transfer failed", msg)

    def _cancelled(self):
        self._end()
        self.panel.finish("Transfer cancelled", False)
        self._log("Transfer cancelled")
        self.history.add(TransferResult("send", False, getattr(self, "_last_target", ""), "",
                                        message="Cancelled", cancelled=True))
        self.transfer_recorded.emit()

    def shutdown(self):
        self.timer.stop()
        for w in self._scanners.values():
            w.cancel.set()
        if self._probe_worker and self._probe_worker.isRunning():
            self._probe_worker.wait(1000)
        if self.worker and self.worker.isRunning():
            self.worker.cancel.set()
            self.worker.wait(3000)
