"""Command-line mode (no GUI needed).

    python main.py --cli receive [--dir FOLDER]
    python main.py --cli send HOST PATH [PATH ...] [--zip]
    python main.py --cli discover
"""
from __future__ import annotations

import argparse
import sys
import threading
import time

from .config import DEFAULT_SAVE_DIR, TRANSFER_PORT
from .discovery import Discovery
from .netutil import describe_link, hostname
from .protocol import TransferCancelled, TransferError
from .transfer import (ReceiverServer, dedupe_toplevel, scan_path, send_transfer)
from .utils import format_bytes, format_duration, format_speed


def _bar(p) -> None:
    pct = int(p.fraction * 100)
    line = (f"\r[{'#' * (pct // 4):<25}] {pct:3d}%  {format_speed(p.speed):<26} "
            f"ETA {format_duration(p.eta)}  {p.current_file[:30]:<30}")
    sys.stdout.write(line)
    sys.stdout.flush()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="lanshare", description="LANShare command line")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("receive", help="wait for files and save them")
    r.add_argument("--dir", default=str(DEFAULT_SAVE_DIR))
    r.add_argument("--port", type=int, default=TRANSFER_PORT)
    s = sub.add_parser("send", help="send files/folders to a receiver")
    s.add_argument("host")
    s.add_argument("paths", nargs="+")
    s.add_argument("--port", type=int, default=TRANSFER_PORT)
    s.add_argument("--zip", action="store_true", help="compress to ZIP before sending")
    sub.add_parser("discover", help="list receivers found on the LAN")
    args = ap.parse_args(argv)

    if args.cmd == "discover":
        d = Discovery(hostname())
        d.start_listening()
        print(describe_link(), "\nListening for receivers (5 s) ...")
        time.sleep(5)
        for p in d.peers():
            print(f"  {p.label}  port {p.port}")
        d.stop()
        return 0

    if args.cmd == "receive":
        disc = Discovery(hostname(), args.port)
        srv = ReceiverServer(lambda: args.dir, port=args.port,
                             on_event=lambda m: print("\n" + m),
                             on_progress=_bar)
        try:
            srv.start()
        except TransferError as exc:
            print(exc)
            return 1
        disc.start_announcing()
        print(describe_link(), f"\nSaving to: {args.dir}\nPress Ctrl+C to stop.")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        disc.stop()
        srv.stop()
        return 0

    # send
    groups = []
    for path in args.paths:
        items, skipped = scan_path(path)
        for sk in skipped:
            print("skipped:", sk)
        groups.append(items)
    items = dedupe_toplevel(groups)
    total = sum(i.size for i in items)
    print(f"Sending {len([i for i in items if i.kind == 'file'])} file(s), {format_bytes(total)} "
          f"to {args.host}:{args.port}")
    try:
        res = send_transfer(args.host, args.port, items, sender_name=hostname(),
                            compress=args.zip, on_progress=_bar)
    except (TransferError, TransferCancelled) as exc:
        print(f"\nFAILED: {exc}")
        return 1
    print(f"\nDone: {format_bytes(res.bytes)} in {format_duration(res.duration)} "
          f"at {format_speed(res.avg_speed)}")
    return 0 if res.ok else 2
