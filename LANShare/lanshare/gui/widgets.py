"""Reusable widgets: Card, DropArea, TransferPanel, app icon."""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import (QColor, QFontMetrics, QIcon, QLinearGradient, QPainter,
                           QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..transfer import Progress
from ..utils import format_bytes, format_duration
from . import styles


# ---------------------------------------------------------------- app icon
def make_pixmap(size: int = 256) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 256.0
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0, QColor(styles.NAVY))
    grad.setColorAt(0.55, QColor(styles.BLUE))
    grad.setColorAt(1, QColor("#2bb673"))
    p.setBrush(grad)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(int(8 * s), int(8 * s), int(240 * s), int(240 * s), 56 * s, 56 * s)
    pen = QPen(QColor("white"), 17 * s, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(QPointF(58 * s, 100 * s), QPointF(176 * s, 100 * s))
    p.drawLine(QPointF(198 * s, 156 * s), QPointF(80 * s, 156 * s))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("white"))
    p.drawPolygon(QPolygonF([QPointF(210 * s, 100 * s), QPointF(168 * s, 70 * s),
                             QPointF(168 * s, 130 * s)]))
    p.setBrush(QColor(styles.ORANGE))
    p.drawPolygon(QPolygonF([QPointF(46 * s, 156 * s), QPointF(88 * s, 126 * s),
                             QPointF(88 * s, 186 * s)]))
    p.end()
    return pm


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 32, 48, 64, 128, 256):
        icon.addPixmap(make_pixmap(size))
    return icon


# -------------------------------------------------------------------- card
class Card(QFrame):
    """White rounded panel with a title (optionally a numbered badge)."""

    def __init__(self, title: str, badge: str | None = None, accent: str = styles.BLUE,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 9, 12, 9)
        outer.setSpacing(5)
        head = QHBoxLayout()
        head.setSpacing(8)
        if badge:
            b = QLabel(badge)
            b.setObjectName("Badge")
            b.setStyleSheet(f"background:{accent};")
            b.setAlignment(Qt.AlignmentFlag.AlignCenter)
            head.addWidget(b)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("CardTitle")
        head.addWidget(self.title_label)
        head.addStretch(1)
        self.head = head
        outer.addLayout(head)
        self.body = QVBoxLayout()
        self.body.setSpacing(6)
        outer.addLayout(self.body)


# ---------------------------------------------------------------- drop area
class DropArea(QFrame):
    """Drag files / folders here."""
    pathsDropped = Signal(list)

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("DropArea")
        self.setAcceptDrops(True)
        self.setProperty("hover", False)
        self.setMinimumHeight(40)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        self.label = QLabel(text)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setObjectName("Muted")
        lay.addWidget(self.label)

    def _hover(self, on: bool) -> None:
        self.setProperty("hover", on)
        st = self.style()
        if st is not None:
            st.unpolish(self)
            st.polish(self)

    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md is not None and md.hasUrls():
            e.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        md = e.mimeData()
        if md is None:
            return
        paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        if paths:
            self.pathsDropped.emit(paths)
            e.acceptProposedAction()


# ------------------------------------------------------------- stat tile
class StatTile(QFrame):
    def __init__(self, label: str, value: str = "-", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("StatTile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(1)
        self._label = QLabel(label.upper())
        self._label.setObjectName("StatLabel")
        self._value = QLabel(value)
        self._value.setObjectName("StatValue")
        self._sub = QLabel("")
        self._sub.setObjectName("Muted")
        lay.addWidget(self._label)
        lay.addWidget(self._value)
        lay.addWidget(self._sub)

    def set(self, value: str, sub: str = "") -> None:
        self._value.setText(value)
        self._sub.setText(sub)


# ---------------------------------------------------------- transfer panel
class TransferPanel(QWidget):
    """Progress bar + live speed / size / files / ETA tiles."""

    def __init__(self, receive: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.status = QLabel("Ready")
        self.status.setStyleSheet("font-weight:700;")
        lay.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        if receive:
            self.bar.setObjectName("RecvBar")
        lay.addWidget(self.bar)
        self.current = QLabel("")
        self.current.setObjectName("Muted")
        lay.addWidget(self.current)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.t_speed = StatTile("Speed")
        self.t_size = StatTile("Transferred")
        self.t_files = StatTile("Files")
        self.t_time = StatTile("Elapsed / ETA")
        for i, t in enumerate((self.t_speed, self.t_size, self.t_files, self.t_time)):
            grid.addWidget(t, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        self.reset()

    def reset(self, text: str = "Ready") -> None:
        self.status.setText(text)
        self.status.setStyleSheet("font-weight:700;")
        self.bar.setValue(0)
        self.bar.setFormat("0%")
        self.current.setText("")
        self.t_speed.set("0 MB/s", "0 Mbps")
        self.t_size.set("0 B", "of 0 B")
        self.t_files.set("0 / 0")
        self.t_time.set("00:00", "ETA --:--")

    def set_progress(self, p: Progress) -> None:
        if p.phase in ("connecting", "waiting", "compressing", "extracting", "verifying"):
            self.status.setText(p.message or p.phase.title())
        elif p.phase == "transferring":
            self.status.setText(p.message or "Transferring ...")
        self.status.setStyleSheet("font-weight:700;")
        self.bar.setValue(int(p.fraction * 1000))
        self.bar.setFormat(f"{p.fraction * 100:.1f}%")
        fm = QFontMetrics(self.current.font())
        self.current.setText(fm.elidedText(p.current_file, Qt.TextElideMode.ElideMiddle, 640)
                             if p.current_file else "")
        mb = p.speed / (1024 * 1024)
        self.t_speed.set(f"{mb:,.2f} MB/s", f"{p.speed * 8 / 1e6:,.0f} Mbps")
        self.t_size.set(format_bytes(p.done_bytes), f"of {format_bytes(p.total_bytes)}")
        self.t_files.set(f"{p.done_files} / {p.total_files}")
        self.t_time.set(format_duration(p.elapsed), f"ETA {format_duration(p.eta)}")

    def finish(self, text: str, ok: bool) -> None:
        colour = styles.GREEN if ok else styles.RED
        self.status.setText(text)
        self.status.setStyleSheet(f"font-weight:800; color:{colour};")
        if ok:
            self.bar.setValue(1000)
            self.bar.setFormat("100%")


def wrap_scroll(page: QWidget) -> QScrollArea:
    """Wrap a page inside a borderless QScrollArea so widgets never squash on small screens."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(page)
    return area
