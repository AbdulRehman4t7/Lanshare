"""Persistent settings and the transfer history log (JSON files in ~/.lanshare)."""
from __future__ import annotations

import csv
import json
import os
import threading
from dataclasses import asdict
from pathlib import Path

from .config import DATA_DIR, DEFAULT_SAVE_DIR, HISTORY_FILE, HISTORY_LIMIT, SETTINGS_FILE
from .netutil import hostname
from .transfer import TransferResult


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Settings:
    DEFAULTS = {
        "device_name": "",
        "save_dir": str(DEFAULT_SAVE_DIR),
        "auto_accept": True,
        "overwrite": False,
        "auto_extract": True,
        "start_receiver_on_launch": True,
        "compress_default": False,
        "last_manual_ip": "",
    }

    def __init__(self, path: Path = SETTINGS_FILE):
        self.path = Path(path)
        self.data = dict(self.DEFAULTS)
        try:
            self.data.update(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        if not self.data["device_name"]:
            self.data["device_name"] = hostname()
        legacy_default = str(Path.home() / "Downloads" / "LANShare")
        if (self.data.get("save_dir") == legacy_default
                and str(DEFAULT_SAVE_DIR) != legacy_default):
            self.data["save_dir"] = str(DEFAULT_SAVE_DIR)

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value
        self.save()

    def save(self) -> None:
        try:
            _atomic_write(self.path, json.dumps(self.data, indent=2))
        except OSError:
            pass


class HistoryStore:
    COLUMNS = ["timestamp", "direction", "peer", "name", "files", "bytes",
               "duration", "avg_speed", "ok", "message"]

    def __init__(self, path: Path = HISTORY_FILE):
        self.path = Path(path)
        self._lock = threading.Lock()

    def load(self) -> list[dict]:
        with self._lock:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                return data if isinstance(data, list) else []
            except (OSError, ValueError):
                return []

    def add(self, result: TransferResult) -> None:
        row = asdict(result)
        row["cancelled"] = bool(result.cancelled)
        with self._lock:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(data, list):
                    data = []
            except (OSError, ValueError):
                data = []
            data.append(row)
            try:
                _atomic_write(self.path, json.dumps(data[-HISTORY_LIMIT:], indent=1))
            except OSError:
                pass

    def clear(self) -> None:
        with self._lock:
            try:
                _atomic_write(self.path, "[]")
            except OSError:
                pass

    def export_csv(self, dest: str) -> None:
        rows = self.load()
        with open(dest, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=self.COLUMNS, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
