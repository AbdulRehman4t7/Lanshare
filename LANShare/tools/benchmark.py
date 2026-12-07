"""Speed experiments for the report ("Suggested Experiments").

Runs these scenarios and prints a table (also saved to benchmark_results.csv):
  1. one large file
  2. many small files in one folder (worst case for any file-copy tool)
  3. a nested mixed folder
  4. multi-file selection (several medium files at once)
  5. the many-small-files folder again with "Compress to ZIP" (bonus feature; on a fast
     link it costs CPU time, it only pays off on slow links / compressible data)

Usage
  python tools/benchmark.py                       # loopback self-test (no cable needed)
  python tools/benchmark.py --host 169.254.10.5   # REAL test: receiver must be running there
  python tools/benchmark.py --large-mb 1024 --small-count 5000
"""
from __future__ import annotations

import argparse
import csv
import os
import shutil
import socket
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from lanshare.config import TRANSFER_PORT  # noqa: E402
from lanshare.transfer import ReceiverServer, dedupe_toplevel, scan_path, send_transfer  # noqa: E402
from lanshare.utils import format_bytes  # noqa: E402

LOREM = (b"LANShare moves files straight over an Ethernet cable without USB drives or "
         b"internet access. ") * 40


def write_random(path: str, size: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        left = size
        block = os.urandom(1024 * 1024)
        while left > 0:
            n = min(left, len(block))
            f.write(block[:n])
            left -= n


def make_data(root: str, large_mb: int, small_count: int, small_kb: int, multi_count: int,
              multi_mb: int) -> dict:
    s = {}
    p = os.path.join(root, "large", "bigfile.bin")
    write_random(p, large_mb * 1024 * 1024)
    s["1. One large file (%d MB)" % large_mb] = ([os.path.dirname(p)], False)

    d = os.path.join(root, "many_small")
    os.makedirs(d)
    for i in range(small_count):
        with open(os.path.join(d, f"doc_{i:05d}.txt"), "wb") as f:
            f.write((LOREM * (small_kb * 1024 // len(LOREM) + 1))[:small_kb * 1024])
    s["2. %d small files (%d KB each)" % (small_count, small_kb)] = ([d], False)

    m = os.path.join(root, "mixed")
    sizes = [5, 120, 900, 4000, 30000, 8, 650, 12000]
    for i, kb in enumerate(sizes * 4):
        write_random(os.path.join(m, f"level{i % 4}", f"sub{i % 3}", f"file{i}.dat"), kb * 1024)
    s["3. Nested mixed folder (32 files)"] = ([m], False)

    files = []
    for i in range(multi_count):
        fp = os.path.join(root, "multi", f"clip_{i}.bin")
        write_random(fp, multi_mb * 1024 * 1024)
        files.append(fp)
    s["4. Multi-file selection (%d x %d MB)" % (multi_count, multi_mb)] = (files, False)
    s["5. Same small files + Compress to ZIP"] = ([d], True)
    return s


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", help="receiver address; omit for a loopback self-test")
    ap.add_argument("--port", type=int, default=TRANSFER_PORT)
    ap.add_argument("--large-mb", type=int, default=256)
    ap.add_argument("--small-count", type=int, default=1000)
    ap.add_argument("--small-kb", type=int, default=64)
    ap.add_argument("--multi-count", type=int, default=6)
    ap.add_argument("--multi-mb", type=int, default=40)
    ap.add_argument("--out", default="benchmark_results.csv")
    args = ap.parse_args()

    work = tempfile.mkdtemp(prefix="lanshare_bench_")
    server = None
    host, port = args.host, args.port
    try:
        print("Generating test data ...")
        scenarios = make_data(os.path.join(work, "src"), args.large_mb, args.small_count,
                              args.small_kb, args.multi_count, args.multi_mb)
        if not host:
            host, port = "127.0.0.1", free_port()
            dst = os.path.join(work, "dst")
            server = ReceiverServer(lambda: dst, host="127.0.0.1", port=port)
            server.start()
            mode = "LOOPBACK (same PC, no cable - measures software overhead only)"
        else:
            mode = f"REAL LAN transfer to {host}:{port}"
        print(f"Mode: {mode}\n")
        rows = []
        print(f"{'Scenario':<42}{'Files':>7}{'Size':>12}{'Time (s)':>10}{'MB/s':>9}{'Mbps':>8}")
        print("-" * 88)
        for name, (paths, zipped) in scenarios.items():
            items = dedupe_toplevel([scan_path(p)[0] for p in paths])
            nfiles = sum(1 for i in items if i.kind == "file")
            total = sum(i.size for i in items)
            t0 = time.monotonic()
            res = send_transfer(host, port, items, sender_name="benchmark", compress=zipped)
            wall = time.monotonic() - t0
            mbs = total / wall / 1048576
            print(f"{name:<42}{nfiles:>7}{format_bytes(total):>12}{wall:>10.2f}{mbs:>9.1f}"
                  f"{mbs * 8 * 1.048576:>8.0f}")
            rows.append({"scenario": name, "files": nfiles, "bytes": total,
                         "seconds": round(wall, 3), "MB_per_s": round(mbs, 2),
                         "Mbps": round(mbs * 8 * 1.048576, 1), "verified": res.ok,
                         "mode": "loopback" if args.host is None else "LAN"})
        with open(args.out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f"\nSaved: {args.out}   (all files verified with SHA-256: "
              f"{all(r['verified'] for r in rows)})")
        print("Tip: a gigabit cable tops out near 110-118 MB/s; Fast Ethernet near 11 MB/s.")
    finally:
        if server:
            server.stop()
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
