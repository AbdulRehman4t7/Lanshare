
---

## 1. What it does (problem statement)

LANShare is a lightweight Python desktop application with a **Sender mode** and a
**Receiver mode**. It detects connected PCs automatically, sends files/folders/data at full
cable speed, shows the live transfer speed, and saves everything on the other PC
automatically - all without internet access.

## 2. Features

| Poster feature | How LANShare does it |
| --- | --- |
| Fast file & folder send | Raw TCP stream, 1 MiB chunks, 4 MiB socket buffers |
| No USB drive needed | PC-to-PC over the Ethernet cable |
| Peer-to-peer | One program, both PCs run the same app - no server |
| Direct LAN (Ethernet) | Works with a plain cable (auto `169.254.x.x` addresses) |
| Real-time progress | Progress bar, MB/s + Mbps, transferred size, files, elapsed, ETA |
| Easy connect & sync | UDP auto-discovery - receivers show up in the Sender list |
| Offline | No internet used anywhere |
| Bonus: bulk compress & send | "Compress folder to ZIP" option, auto-extracted on arrival |
| Bonus: transfer history log | History page, saved to disk, export to CSV |
| Bonus: auto-discover PCs | UDP broadcast beacons on every network interface |

Extras: drag & drop, send text/data, SHA-256 check of every file, never overwrites existing
files (saves `name (1).ext`), cancel button, safe against corrupted/dangerous paths,
command-line mode, benchmark tool, unit tests.

## 3. Tech stack

Python 3.9+ - **PySide6** (GUI) - **socket** programming (TCP + UDP) - `os` / `shutil` /
`zipfile` - **PyInstaller** (to build the `.exe`) - `psutil` (reads network interfaces).

## 4. Quick start (Windows)

```
1. Connect the LAN cable between the two PCs (turn Wi-Fi off to be sure).
2. Install Python 3.9+ (tick "Add to PATH") - only needed once.
3. Double-click  run_lanshare.bat   on BOTH PCs   (installs PySide6 the first time).
4. On BOTH PCs, click "Allow Firewall" in the app (or right-click setup_firewall.bat
   -> Run as administrator once) so Windows allows LANShare on Ethernet / Public networks.
```

### Run manually (Terminal / PowerShell)

1. Open PowerShell or Command Prompt inside the `LANShare` folder:
   ```powershell
   cd path\to\LANShare
   ```
2. Install dependencies once (uses `python -m pip`, requires internet the first time):
   ```powershell
   python -m pip install -r requirements.txt
   ```
   *(Tip: if drive `C:` is low on space, create a virtual environment on `D:` instead:)*
   ```powershell
   python -m venv D:\lanshare_venv
   D:\lanshare_venv\Scripts\python.exe -m pip install --cache-dir D:\pip_cache -r requirements.txt
   ```
3. Launch the desktop app manually on **both** PCs:
   ```powershell
   python main.py                 # opens Sender + Receiver (auto-listens)
   python main.py --receiver      # opens directly on the Receiver page
   ```
   *(If using a `D:` virtual environment, run `D:\lanshare_venv\Scripts\python.exe main.py`.)*
4. Allow LAN ports in Windows Firewall once as **Administrator** on **both** PCs (or click **Allow Firewall** in the app):
   ```powershell
   netsh advfirewall firewall add rule name="LANShare TCP 50506" dir=in action=allow protocol=TCP localport=50506 profile=any
   netsh advfirewall firewall add rule name="LANShare UDP 50505" dir=in action=allow protocol=UDP localport=50505 profile=any
   ```

### Step-by-step workflow (same as the poster)

1. **Connect LAN cable** between the PCs.
2. **Open LANShare** on both PCs. The receiver starts listening automatically.
3. On the sending PC: **Add Files / Add Folder / Text-Data** (or drag & drop).
4. Choose the receiving PC from the list (it appears by itself).
5. Press **Start Transfer** - the receiving PC **saves automatically** to
   `Downloads\LANShare` (change it on the Receiver page).

### Build a single `.exe`

Double-click `build_exe.bat` -> `dist\LANShare.exe`. Copy that one file to both PCs;
Python is not needed on them.

## 5. How "no IP configuration" works

With a direct cable, Windows gives each PC an automatic private address (`169.254.x.x`).
The Receiver broadcasts a small UDP beacon (port **50505**) on every interface, including
that one. The Sender listens, so the other PC simply appears in the list. If a firewall
blocks discovery you can still type the IP shown on the Receiver page.

## 6. How the transfer protocol works

```
Sender                                   Receiver (TCP 50506)
  | -- manifest (names, sizes, folders) -->  |   checks paths + disk space
  | <-- accept / reject ------------------   |
  | -- file bytes + SHA-256 digest -------> |   one file after another, no waiting
  | -- ...                                   |   writes name.lanshare-part, renames when
  | <-- done (ok / failed files) ----------  |   the SHA-256 matches
```

* Every file is verified; a damaged file is reported and deleted, never kept silently.
* Incomplete files (`.lanshare-part`) are removed if the cable is unplugged or the transfer
  is cancelled.
* Paths like `..\..\x` from the network are rejected (path-traversal protection).

## 7. Project layout

```
LANShare/
  main.py                  start here (GUI, or --cli)
  run_lanshare.bat         one-click start (Windows)
  setup_firewall.bat       opens the two ports (run as admin, once)
  build_exe.bat            builds dist\LANShare.exe
  requirements.txt
  lanshare/
    config.py              ports, chunk size, timeouts
    protocol.py            message framing
    transfer.py            scan, send, receive, verify, ZIP, speed tracking
    discovery.py           UDP auto-discovery
    netutil.py             interface / IP helpers
    storage.py             settings + history log
    utils.py               formatting, safe paths
    cli.py                 command-line mode
    gui/                   PySide6 windows (sender, receiver, history, help)
  tools/
    benchmark.py           speed experiments
    make_icon.py           makes the .exe icon
  tests/test_transfer.py   21 automatic tests
  docs/                    benchmark results
```

## 8. Suggested experiments (from the poster)

Run `python tools/benchmark.py --host <receiver IP>` while the Receiver is open on the
other PC (omit `--host` for a same-PC self-test). It covers:

1. Transfer **large folders** - scenario 3 + 2
2. **Speeds on various files** - scenarios 1-3
3. **Multi-file** transfers - scenario 4
4. Run **without IP configuration** - leave both PCs on automatic IP, use the Sender list

Results are written to `benchmark_results.csv`. A gigabit cable reaches about 110-118 MB/s,
Fast Ethernet about 11 MB/s.

## 9. Mapping to the assignment tasks

| # | Task | Where |
| --- | --- | --- |
| 1 | Develop desktop application | `main.py`, `lanshare/gui/` |
| 2 | Sender interface | Sender page |
| 3 | Receiver interface | Receiver page |
| 4 | LAN cable connection | `discovery.py`, `netutil.py` |
| 5 | File / folder selection | Add Files, Add Folder, drag & drop |
| 6 | Direct data transfer | `transfer.py` (TCP sockets) |
| 7 | Real-time transfer speed | Speed / ETA tiles |
| 8 | Test without USB / internet | `tools/benchmark.py`, `tests/` |

| Evaluation criterion | Evidence |
| --- | --- |
| Working transfer system | Sender + Receiver pages, tests pass |
| High transfer speed | Large buffers, no per-file round trips; benchmark |
| Correct file size & path | Folder tree preserved; size + SHA-256 verified |
| User-friendly UI | Numbered 1-2-3 steps, drag & drop, auto-discovery |
| Error handling | Clear messages for cable/firewall/disk/cancel/corruption |
| Final demo & report | Report document + benchmark CSV |

## 10. Troubleshooting

| Problem | Fix |
| --- | --- |
| Other PC not listed | Check cable; run `setup_firewall.bat` on both; or type its IP |
| "Cannot connect ... Receiver running?" | Press Start Receiving on the other PC; allow firewall |
| Slow speed (~11 MB/s) | Cable or network card is 100 Mbps; use Cat5e/Cat6 and a gigabit port |
| Port already in use | Close the other LANShare window (only one per PC) |
| Windows SmartScreen on the `.exe` | More info -> Run anyway (the exe is unsigned) |

## 11. Command line (optional)

```
python main.py --cli receive --dir D:\Received
python main.py --cli send 169.254.10.5 "C:\Projects" movie.mkv --zip
python main.py --cli discover
```

## 12. Run the tests

```
python -m unittest discover -s tests -v
```

> Security note: LANShare is built for a trusted cable between two PCs. With "Receive &
> save automatically" on, any PC on the same network can send files to you; untick it on
> the Receiver page to get an Accept/Decline prompt for every transfer.
