"""Transfer engine (no GUI code in here, so it can be tested / used from CLI).

Sender side   : scan_path() -> dedupe_toplevel() -> send_transfer()
Receiver side : ReceiverServer
"""
from __future__ import annotations

import copy
import hashlib
import os
import shutil
import socket
import tempfile
import threading
import time
import zipfile
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

from .config import (CHUNK_SIZE, CONNECT_TIMEOUT, DECISION_TIMEOUT, DIGEST_SIZE,
                     PART_SUFFIX, PROTOCOL_VERSION, SOCKET_BUFFER, SOCKET_TIMEOUT,
                     TRANSFER_PORT)
from .netutil import matching_interface
from .protocol import (ProtocolError, TransferCancelled, TransferError, recv_exact,
                       recv_msg, send_msg)
from .utils import (format_bytes, human_list, inside, safe_parts, unique_path)

ProgressCB = Callable[["Progress"], None]

_INCOMPRESSIBLE_EXTS = {
    ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".mpg", ".mpeg",
    ".3gp", ".ts", ".vob", ".mp3", ".aac", ".flac", ".ogg", ".m4a", ".opus",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".avif",
    ".zip", ".rar", ".7z", ".gz", ".bz2", ".xz", ".zst", ".tar", ".iso",
}


# =============================================================================
# Data classes
# =============================================================================
@dataclass
class SendItem:
    kind: str                     # "file" | "dir"
    rel: str                      # path inside the transfer, '/' separated
    size: int = 0
    src: Optional[str] = None     # absolute local path (files)
    data: Optional[bytes] = None  # in-memory payload (text messages)


@dataclass
class Progress:
    direction: str = "send"       # "send" | "receive"
    phase: str = "idle"           # scanning|compressing|connecting|waiting|transferring|extracting|done
    peer: str = ""
    total_bytes: int = 0
    done_bytes: int = 0
    total_files: int = 0
    done_files: int = 0
    current_file: str = ""
    speed: float = 0.0            # bytes / second (smoothed over ~2 s)
    elapsed: float = 0.0
    eta: Optional[float] = None
    message: str = ""

    @property
    def fraction(self) -> float:
        return min(1.0, self.done_bytes / self.total_bytes) if self.total_bytes else 0.0


@dataclass
class TransferResult:
    direction: str
    ok: bool
    peer: str = ""
    name: str = ""
    files: int = 0
    bytes: int = 0
    duration: float = 0.0
    avg_speed: float = 0.0
    message: str = ""
    cancelled: bool = False
    failed: list = field(default_factory=list)
    saved_to: list = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


# =============================================================================
# Progress / speed tracking
# =============================================================================
class ProgressTracker:
    """Collects byte counts and calls `callback` ~10x per second."""

    def __init__(self, direction: str, peer: str, callback: Optional[ProgressCB],
                 total_bytes: int = 0, total_files: int = 0):
        self.p = Progress(direction=direction, peer=peer,
                          total_bytes=total_bytes, total_files=total_files)
        self._cb = callback
        self._t0 = time.monotonic()
        self._last_emit = 0.0
        self._samples: deque = deque()

    def reset(self, total_bytes: int, total_files: int) -> None:
        self.p.total_bytes, self.p.total_files = total_bytes, total_files
        self.p.done_bytes = self.p.done_files = 0
        self._t0 = time.monotonic()
        self._samples.clear()
        self.p.speed, self.p.eta = 0.0, None

    def phase(self, phase: str, message: str = "") -> None:
        self.p.phase, self.p.message = phase, message
        self.emit(force=True)

    def file_started(self, name: str) -> None:
        self.p.current_file = name
        self.emit(force=True)

    def file_done(self) -> None:
        self.p.done_files += 1
        self.emit(force=True)

    def add(self, n: int) -> None:
        self.p.done_bytes += n
        now = time.monotonic()
        self._samples.append((now, self.p.done_bytes))
        while len(self._samples) > 1 and now - self._samples[0][0] > 2.0:
            self._samples.popleft()
        self.emit()

    def emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_emit < 0.1:
            return
        self._last_emit = now
        p = self.p
        p.elapsed = now - self._t0
        if self._samples:
            t0, b0 = self._samples[0]
            dt = now - t0
            if dt > 0.05:
                p.speed = (p.done_bytes - b0) / dt
            elif p.speed == 0 and p.elapsed > 0.005:
                p.speed = p.done_bytes / p.elapsed
        remaining = max(0, p.total_bytes - p.done_bytes)
        p.eta = remaining / p.speed if p.speed > 1 else None
        if self._cb:
            self._cb(copy.copy(p))


# =============================================================================
# Sender: scanning
# =============================================================================
def scan_path(path: str, cancel: Optional[threading.Event] = None):
    """Scan one file or folder. Returns (items, skipped_messages)."""
    path = os.path.abspath(path)
    base = os.path.basename(path.rstrip("\\/")) or path.replace(":", "").strip("\\/") or "drive"
    items: list[SendItem] = []
    skipped: list[str] = []

    if os.path.isfile(path):
        items.append(SendItem("file", base, os.path.getsize(path), path))
        return items, skipped
    if not os.path.isdir(path):
        raise TransferError(f"Not found: {path}")

    items.append(SendItem("dir", base))

    def on_err(err):
        skipped.append(f"{err.filename}: {err.strerror}")

    for root, dirs, files in os.walk(path, onerror=on_err):
        if cancel is not None and cancel.is_set():
            raise TransferCancelled()
        rel_root = os.path.relpath(root, path)
        prefix = [base] if rel_root == "." else [base] + rel_root.split(os.sep)
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
        for d in dirs:
            items.append(SendItem("dir", "/".join(prefix + [d])))
        for f in files:
            fp = os.path.join(root, f)
            try:
                size = os.path.getsize(fp)
                if not os.access(fp, os.R_OK):
                    raise PermissionError("not readable")
            except OSError as exc:
                skipped.append(f"{fp}: {exc}")
                continue
            items.append(SendItem("file", "/".join(prefix + [f]), size, fp))
    return items, skipped


def dedupe_toplevel(groups: list[list[SendItem]]) -> list[SendItem]:
    """Merge several scanned selections; rename clashing top-level names."""
    used: set[str] = set()
    merged: list[SendItem] = []
    for group in groups:
        if not group:
            continue
        top = group[0].rel.split("/")[0]
        new_top, n = top, 1
        while new_top.lower() in used:
            n += 1
            stem, ext = os.path.splitext(top)
            new_top = f"{stem} ({n}){ext}"
        used.add(new_top.lower())
        for it in group:
            if new_top != top:
                parts = it.rel.split("/")
                parts[0] = new_top
                it = SendItem(it.kind, "/".join(parts), it.size, it.src, it.data)
            merged.append(it)
    return merged


def text_item(text: str) -> SendItem:
    data = text.encode("utf-8")
    name = f"message_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    return SendItem("file", name, len(data), None, data)


# =============================================================================
# Sender: archive (bonus: bulk compress & send)
# =============================================================================
def _build_archive(items: list[SendItem], zip_path: str, tracker: ProgressTracker,
                   cancel: threading.Event) -> None:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=1,
                         allowZip64=True) as zf:
        for it in items:
            if cancel.is_set():
                raise TransferCancelled()
            if it.kind == "dir":
                zf.writestr(it.rel.rstrip("/") + "/", b"")
                continue
            tracker.file_started(it.rel)
            ext = os.path.splitext(it.rel)[1].lower()
            comp_type = zipfile.ZIP_STORED if ext in _INCOMPRESSIBLE_EXTS else zipfile.ZIP_DEFLATED
            if it.data is not None:
                zinfo = zipfile.ZipInfo(it.rel)
                zinfo.compress_type = comp_type
                zf.writestr(zinfo, it.data)
                tracker.add(len(it.data))
            else:
                zinfo = zipfile.ZipInfo.from_file(it.src, arcname=it.rel)
                zinfo.compress_type = comp_type
                with open(it.src, "rb") as src, zf.open(zinfo, "w", force_zip64=True) as dst:
                    while True:
                        chunk = src.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        if cancel.is_set():
                            raise TransferCancelled()
                        dst.write(chunk)
                        tracker.add(len(chunk))
            tracker.file_done()


def _safe_replace(src: str, dst: str) -> None:
    """Rename `src` -> `dst`, retrying briefly if Windows AV/Explorer locks the file."""
    for attempt in range(8):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.15)


def probe_receiver(host: str, port: int = TRANSFER_PORT, timeout: float = 3.0) -> tuple[bool, str]:
    """Check if a LANShare Receiver is reachable on (host, port). Returns (ok, message)."""
    peer = f"{host}:{port}"
    sock = None
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.settimeout(timeout)
        send_msg(sock, {"type": "ping", "version": PROTOCOL_VERSION})
        reply = recv_msg(sock, timeout=timeout)
        if reply.get("type") == "pong":
            name = reply.get("name") or host
            return True, f"Connected! LANShare Receiver ({name}) is ready at {peer}."
        return False, f"Connected to {peer}, but it does not appear to be LANShare."
    except (OSError, ProtocolError, ConnectionError) as exc:
        msg = _friendly(exc, peer)
        if not host.startswith("127.") and matching_interface(host) is None:
            msg += (f"\n\nTip: {host} is not on the same subnet as any active network adapter "
                    f"on this PC. Check the Ethernet cable or IP address.")
        return False, msg
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def _tune_socket(sock: socket.socket) -> None:
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    for opt in (socket.SO_SNDBUF, socket.SO_RCVBUF):
        try:
            sock.setsockopt(socket.SOL_SOCKET, opt, SOCKET_BUFFER)
        except OSError:
            pass


def _friendly(exc: BaseException, peer: str) -> str:
    if isinstance(exc, ConnectionRefusedError):
        return (f"Cannot connect to {peer}. Is the Receiver running on that PC? "
                "(Check the cable and allow LANShare in the Windows Firewall.)")
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "Connection timed out - the other PC stopped responding."
    if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        return "Connection lost - the cable was unplugged or the other PC closed LANShare."
    if isinstance(exc, ConnectionError):
        return str(exc)
    if isinstance(exc, socket.gaierror):
        return f"Unknown computer name / address: {peer}"
    if isinstance(exc, OSError):
        return f"Network/file error: {exc}"
    return str(exc)


# =============================================================================
# Sender: the transfer itself
# =============================================================================
def send_transfer(host: str, port: int, items: list[SendItem], *,
                  sender_name: str = "", compress: bool = False,
                  cancel: Optional[threading.Event] = None,
                  on_progress: Optional[ProgressCB] = None) -> TransferResult:
    """Send `items` to a LANShare receiver. Raises TransferError / TransferCancelled."""
    cancel = cancel or threading.Event()
    peer = f"{host}:{port}"
    file_items = [i for i in items if i.kind == "file"]
    if not items:
        raise TransferError("Nothing selected to send.")
    for it in file_items:
        if it.src and not os.path.exists(it.src):
            raise TransferError(f"File not found (moved or deleted?): {it.src}")

    raw_bytes = sum(i.size for i in file_items)
    tracker = ProgressTracker("send", peer, on_progress, raw_bytes, len(file_items))
    tmp_dir = None
    sock = None
    payload = "text" if (len(file_items) == 1 and len(items) == 1
                         and file_items[0].data is not None) else "files"
    top_levels = list(dict.fromkeys(i.rel.split("/")[0] for i in items))
    display_name = human_list(top_levels)
    try:
        # ---- optional compression ---------------------------------------
        if compress:
            tmp_base = tempfile.gettempdir()
            try:
                if shutil.disk_usage(tmp_base).free < raw_bytes + 32 * 1024 * 1024:
                    for it in file_items:
                        if it.src:
                            cand = os.path.dirname(it.src)
                            if os.path.isdir(cand) and shutil.disk_usage(cand).free > shutil.disk_usage(tmp_base).free:
                                tmp_base = cand
                                break
            except OSError:
                pass
            tmp_dir = tempfile.mkdtemp(prefix="lanshare_", dir=tmp_base)
            tops = sorted({i.rel.split("/")[0] for i in items})
            zip_name = (tops[0] if len(tops) == 1 else
                        f"LANShare_bundle_{datetime.now().strftime('%Y%m%d_%H%M%S')}") + ".zip"
            zip_path = os.path.join(tmp_dir, "bundle.zip")
            tracker.phase("compressing", "Compressing to ZIP...")
            _build_archive(items, zip_path, tracker, cancel)
            zsize = os.path.getsize(zip_path)
            items = [SendItem("file", zip_name, zsize, zip_path)]
            file_items = items
            payload = "archive"
            tracker.reset(zsize, 1)

        total = sum(i.size for i in file_items)
        tracker.reset(total, len(file_items))

        # ---- connect ----------------------------------------------------
        tracker.phase("connecting", f"Connecting to {peer} ...")
        try:
            sock = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT)
        except OSError as exc:
            raise TransferError(_friendly(exc, peer)) from exc
        _tune_socket(sock)
        sock.settimeout(SOCKET_TIMEOUT)

        manifest = {
            "type": "manifest", "version": PROTOCOL_VERSION, "sender": sender_name,
            "payload": payload, "total_bytes": total, "file_count": len(file_items),
            "items": [{"kind": i.kind, "path": i.rel, "size": i.size} for i in items],
        }
        send_msg(sock, manifest)

        # ---- wait for accept --------------------------------------------
        tracker.phase("waiting", "Waiting for the receiver to accept ...")
        reply = recv_msg(sock, cancel=cancel, timeout=DECISION_TIMEOUT)
        if reply.get("type") == "reject":
            raise TransferError(f"Receiver declined: {reply.get('reason', 'no reason given')}")
        if reply.get("type") != "accept":
            raise ProtocolError("Unexpected reply from receiver")

        # ---- stream the data --------------------------------------------
        tracker.reset(total, len(file_items))
        tracker.phase("transferring", "Sending ...")
        t_start = time.monotonic()
        buf = bytearray(CHUNK_SIZE)
        view = memoryview(buf)
        for it in file_items:
            tracker.file_started(it.rel)
            h = hashlib.sha256()
            sent = 0
            if it.data is not None:
                for off in range(0, len(it.data), CHUNK_SIZE):
                    if cancel.is_set():
                        raise TransferCancelled()
                    part = it.data[off:off + CHUNK_SIZE]
                    h.update(part)
                    sock.sendall(part)
                    tracker.add(len(part))
                sent = len(it.data)
            else:
                try:
                    with open(it.src, "rb") as f:
                        while sent < it.size:
                            if cancel.is_set():
                                raise TransferCancelled()
                            n = f.readinto(view[:min(CHUNK_SIZE, it.size - sent)])
                            if not n:
                                raise TransferError(f"File changed while sending: {it.rel}")
                            h.update(view[:n])
                            sock.sendall(view[:n])
                            sent += n
                            tracker.add(n)
                except OSError as exc:
                    if isinstance(exc, (ConnectionError, socket.timeout)):
                        raise
                    raise TransferError(f"Cannot read {it.rel}: {exc}") from exc
            sock.sendall(h.digest())
            tracker.file_done()
        duration = max(time.monotonic() - t_start, 1e-6)

        # ---- final verdict ----------------------------------------------
        tracker.phase("verifying", "Receiver is verifying files ...")
        while True:
            done = recv_msg(sock, cancel=cancel, timeout=DECISION_TIMEOUT)
            if done.get("type") == "progress":
                tracker.phase(str(done.get("phase") or "extracting"),
                              str(done.get("message") or "Receiver is finishing up ..."))
                continue
            break
        failed = done.get("failed", [])
        ok = bool(done.get("ok")) and not failed
        tracker.phase("done", "Transfer complete" if ok else "Finished with errors")
        return TransferResult(
            "send", ok, peer, display_name, len(file_items), total, duration,
            total / duration,
            "Transfer complete" if ok else f"{len(failed)} file(s) failed verification",
            failed=failed, saved_to=done.get("saved_to", []))
    except TransferCancelled:
        raise
    except (TransferError, ProtocolError):
        raise
    except (OSError, ConnectionError) as exc:
        raise TransferError(_friendly(exc, peer)) from exc
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


# =============================================================================
# Receiver
# =============================================================================
class ReceiverServer:
    """Listens on TCP, accepts transfers and saves them automatically."""

    def __init__(self, get_save_dir: Callable[[], str], *, host: str = "0.0.0.0",
                 port: int = TRANSFER_PORT, auto_accept: bool = True,
                 overwrite: bool = False, auto_extract: bool = True,
                 on_event: Optional[Callable[[str], None]] = None,
                 on_progress: Optional[ProgressCB] = None,
                 on_incoming: Optional[Callable[[dict], bool]] = None,
                 on_complete: Optional[Callable[[TransferResult], None]] = None,
                 on_text: Optional[Callable[[str, str], None]] = None):
        self.get_save_dir = get_save_dir
        self.host, self.port = host, port
        self.auto_accept, self.overwrite, self.auto_extract = auto_accept, overwrite, auto_extract
        self.on_event = on_event or (lambda m: None)
        self.on_progress = on_progress
        self.on_incoming = on_incoming
        self.on_complete = on_complete or (lambda r: None)
        self.on_text = on_text
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._busy = threading.Lock()
        self._cancel = threading.Event()

    # ------------------------------------------------------------- control
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((self.host, self.port))
        except OSError as exc:
            sock.close()
            raise TransferError(f"Cannot listen on port {self.port}: {exc}") from exc
        sock.listen(8)
        sock.settimeout(0.5)
        self._sock = sock
        self._stop.clear()
        self._thread = threading.Thread(target=self._accept_loop, name="lanshare-recv", daemon=True)
        self._thread.start()
        self.on_event(f"Receiver started - listening on port {self.port}")

    def stop(self) -> None:
        self._stop.set()
        self._cancel.set()
        if self._thread:
            self._thread.join(timeout=3)
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        self._thread = self._sock = None
        self.on_event("Receiver stopped")

    def cancel_current(self) -> None:
        self._cancel.set()

    # --------------------------------------------------------- accept loop
    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn, addr[0]), daemon=True).start()

    # ------------------------------------------------------------- handler
    def _handle(self, conn: socket.socket, ip: str) -> None:
        holding = False

        def release_busy() -> None:
            nonlocal holding
            if holding:
                holding = False
                self._busy.release()

        try:
            _tune_socket(conn)
            conn.settimeout(SOCKET_TIMEOUT)
            try:
                manifest = recv_msg(conn, timeout=SOCKET_TIMEOUT)
            except (ProtocolError, ConnectionError, OSError):
                return                       # port scanner / foreign client
            mtype = manifest.get("type")
            if mtype == "ping":
                try:
                    send_msg(conn, {"type": "pong", "name": socket.gethostname()})
                except OSError:
                    pass
                return
            if mtype != "manifest":
                return
            if not self._busy.acquire(blocking=False):
                send_msg(conn, {"type": "reject", "reason": "Receiver is busy with another transfer"})
                return
            holding = True
            self._cancel.clear()
            self._receive(conn, ip, manifest, release_busy)
        except Exception as exc:              # last-resort safety net
            self.on_event(f"Error: {exc}")
        finally:
            try:
                conn.close()
            except OSError:
                pass
            release_busy()

    # ------------------------------------------------------------- receive
    def _receive(self, conn: socket.socket, ip: str, manifest: dict,
                 release_busy: Callable[[], None]) -> None:
        sender = str(manifest.get("sender") or ip)
        peer = f"{sender} ({ip})"
        t_begin = time.monotonic()
        tracker = None
        written_tops: list[str] = []
        part_file: Optional[str] = None
        try:
            # ---- validate manifest --------------------------------------
            raw_items = manifest.get("items")
            if not isinstance(raw_items, list) or not raw_items:
                raise ProtocolError("Empty transfer")
            entries = []
            for r in raw_items:
                kind, size = r.get("kind"), int(r.get("size", 0))
                parts = safe_parts(r.get("path", ""))
                if kind not in ("file", "dir") or not parts or size < 0:
                    raise ProtocolError("Invalid item in manifest")
                entries.append((kind, parts, size))
            payload = manifest.get("payload", "files")
            files = [e for e in entries if e[0] == "file"]
            total = sum(e[2] for e in files)
            dirs_n = len(entries) - len(files)
            top_names = sorted({e[1][0] for e in entries})
            info = {"ip": ip, "sender": sender, "files": len(files), "dirs": dirs_n,
                    "total_bytes": total, "payload": payload, "names": top_names,
                    "summary": human_list(top_names)}

            # ---- accept / reject ----------------------------------------
            if not self.auto_accept and self.on_incoming is not None:
                if not self.on_incoming(info):
                    send_msg(conn, {"type": "reject", "reason": "Declined by the receiver"})
                    self.on_event(f"Declined transfer from {peer}")
                    return
            save_dir = str(self.get_save_dir())
            try:
                os.makedirs(save_dir, exist_ok=True)
                free = shutil.disk_usage(save_dir).free
            except OSError as exc:
                send_msg(conn, {"type": "reject", "reason": f"Cannot use save folder: {exc}"})
                self.on_event(f"Save folder error: {exc}")
                return
            headroom = min(32 * 1024 * 1024, max(512 * 1024, total // 10))
            if free < total + headroom:
                send_msg(conn, {"type": "reject", "reason":
                                f"Not enough disk space in {save_dir} (need {format_bytes(total)}, "
                                f"free {format_bytes(free)})"})
                self.on_event(f"Rejected: not enough disk space in {save_dir}")
                return
            send_msg(conn, {"type": "accept"})
            self.on_event(f"Receiving {info['summary']} from {peer} - "
                          f"{len(files)} file(s), {format_bytes(total)}")

            # ---- unique top-level names ---------------------------------
            top_map: dict[str, str] = {}
            reserved: set[str] = set()
            for name in top_names:
                dest = os.path.join(save_dir, name)
                if not self.overwrite:
                    dest = unique_path(dest, reserved)
                reserved.add(dest.lower())
                top_map[name] = os.path.basename(dest)
                written_tops.append(dest)

            def dest_of(parts: list[str]) -> str:
                p = os.path.join(save_dir, top_map[parts[0]], *parts[1:])
                if not inside(save_dir, os.path.dirname(p) or save_dir):
                    raise ProtocolError("Path escapes the save folder")
                return p

            tracker = ProgressTracker("receive", peer, self.on_progress, total, len(files))
            tracker.phase("transferring", "Receiving ...")
            t_start = time.monotonic()
            for kind, parts, _ in entries:
                if kind == "dir":
                    os.makedirs(dest_of(parts), exist_ok=True)

            # ---- stream files -------------------------------------------
            failed: list[str] = []
            buf = bytearray(CHUNK_SIZE)
            view = memoryview(buf)
            received_total = 0
            conn.settimeout(min(1.0, SOCKET_TIMEOUT))
            for kind, parts, size in files:
                dest = dest_of(parts)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                part_file = dest + PART_SUFFIX
                tracker.file_started("/".join(parts))
                h = hashlib.sha256()
                got = 0
                last_activity = time.monotonic()
                with open(part_file, "wb") as out:
                    while got < size:
                        if self._cancel.is_set() or self._stop.is_set():
                            raise TransferCancelled()
                        try:
                            n = conn.recv_into(view[:min(CHUNK_SIZE, size - got)])
                        except socket.timeout:
                            if self._cancel.is_set() or self._stop.is_set():
                                raise TransferCancelled()
                            if time.monotonic() - last_activity >= SOCKET_TIMEOUT:
                                raise
                            continue
                        if n == 0:
                            raise ConnectionError("Connection closed by the other PC")
                        last_activity = time.monotonic()
                        h.update(view[:n])
                        out.write(view[:n])
                        got += n
                        tracker.add(n)
                digest = recv_exact(conn, DIGEST_SIZE, cancel=self._cancel, timeout=SOCKET_TIMEOUT)
                if digest == h.digest() and os.path.getsize(part_file) == size:
                    _safe_replace(part_file, dest)
                    received_total += size
                else:
                    os.remove(part_file)
                    failed.append("/".join(parts))
                    self.on_event(f"Verification FAILED: {'/'.join(parts)}")
                part_file = None
                tracker.file_done()
            duration = max(time.monotonic() - t_start, 1e-6)

            # ---- text message -------------------------------------------
            if payload == "text" and files and not failed and self.on_text:
                try:
                    with open(dest_of(files[0][1]), "r", encoding="utf-8", errors="replace") as fh:
                        self.on_text(fh.read(), dest_of(files[0][1]))
                except OSError:
                    pass

            # ---- zip bundle: extract ------------------------------------
            if payload == "archive" and self.auto_extract and not failed and files:
                zip_path = dest_of(files[0][1])
                try:
                    written_tops = self._extract(zip_path, save_dir, tracker, conn=conn)
                    os.remove(zip_path)
                except Exception as exc:
                    self.on_event(f"Could not extract ZIP (kept as .zip): {exc}")

            ok = not failed
            tracker.phase("done", "Transfer complete" if ok else "Finished with errors")
            release_busy()                # ready for the next transfer immediately
            send_msg(conn, {"type": "done", "ok": ok, "files": len(files),
                            "bytes": received_total, "failed": failed,
                            "saved_to": written_tops})
            result = TransferResult(
                "receive", ok, peer, info["summary"], len(files) - len(failed),
                received_total, duration, received_total / duration,
                "Transfer complete" if ok else f"{len(failed)} file(s) failed verification",
                failed=failed, saved_to=written_tops)
            self.on_event(f"{'Saved' if ok else 'Finished with errors'}: {info['summary']} "
                          f"({format_bytes(received_total)}) -> {save_dir}")
            self.on_complete(result)

        except TransferCancelled:
            self._discard(part_file)
            self.on_event("Transfer cancelled on this PC")
            self.on_complete(TransferResult("receive", False, peer, "", message="Cancelled",
                                            cancelled=True,
                                            duration=time.monotonic() - t_begin))
        except ProtocolError as exc:
            self._discard(part_file)
            self.on_event(f"Rejected transfer: {exc}")
            try:
                send_msg(conn, {"type": "reject", "reason": str(exc)})
            except OSError:
                pass
        except (OSError, ConnectionError) as exc:
            self._discard(part_file)
            msg = _friendly(exc, peer)
            self.on_event(f"Transfer interrupted: {msg}")
            self.on_complete(TransferResult("receive", False, peer, "", message=msg,
                                            duration=time.monotonic() - t_begin))

    @staticmethod
    def _discard(part_file: Optional[str]) -> None:
        if part_file and os.path.exists(part_file):
            try:
                os.remove(part_file)
            except OSError:
                pass

    def _extract(self, zip_path: str, save_dir: str, tracker: ProgressTracker,
                 conn: Optional[socket.socket] = None) -> list[str]:
        """Safely extract a received ZIP bundle into the save folder."""
        last_keepalive = time.monotonic()
        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            tops = sorted({safe_parts(i.filename)[0] for i in infos if safe_parts(i.filename)})
            reserved: set[str] = set()
            top_map = {}
            for t in tops:
                dest = os.path.join(save_dir, t)
                if not self.overwrite:
                    dest = unique_path(dest, reserved)
                reserved.add(dest.lower())
                top_map[t] = dest
            files = [i for i in infos if not i.is_dir()]
            tracker.reset(sum(i.file_size for i in files), len(files))
            tracker.phase("extracting", "Extracting ZIP ...")
            for info in infos:
                parts = safe_parts(info.filename)
                if not parts:
                    continue
                dest = os.path.join(top_map[parts[0]], *parts[1:])
                if not inside(save_dir, dest):
                    raise ProtocolError("ZIP entry escapes the save folder")
                if info.is_dir():
                    os.makedirs(dest, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                tracker.file_started("/".join(parts))
                with zf.open(info) as src, open(dest, "wb") as dst:
                    while True:
                        chunk = src.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        dst.write(chunk)
                        tracker.add(len(chunk))
                        now = time.monotonic()
                        if conn is not None and now - last_keepalive >= 2.0:
                            last_keepalive = now
                            try:
                                send_msg(conn, {
                                    "type": "progress",
                                    "phase": "extracting",
                                    "message": "Receiver is extracting ZIP ...",
                                })
                            except OSError:
                                conn = None
                tracker.file_done()
            return list(top_map.values())
