"""Creates assets/lanshare.ico + lanshare.png for the .exe (needs PySide6)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtGui import QGuiApplication  # noqa: E402
from lanshare.gui.widgets import make_pixmap  # noqa: E402

app = QGuiApplication([])
out = os.path.join(os.path.dirname(__file__), "..", "assets")
os.makedirs(out, exist_ok=True)
make_pixmap(256).save(os.path.join(out, "lanshare.png"))
ok = make_pixmap(256).save(os.path.join(out, "lanshare.ico"), "ICO")
print("icon written:", ok)
