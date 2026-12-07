"""LANShare launcher.

    python main.py                 -> GUI (Sender / Receiver / History)
    python main.py --receiver      -> GUI, opens on the Receiver page
    python main.py --cli ...       -> command-line mode (see lanshare/cli.py)
"""
import os
import subprocess
import sys


def _fallback_venv_python() -> str | None:
    root = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(root, ".venv", "Scripts", "python.exe"),
        os.path.join(root, ".venv", "bin", "python"),
        r"D:\lanshare_venv\Scripts\python.exe",
    ]
    cur = os.path.abspath(sys.executable).lower()
    for cand in candidates:
        if os.path.isfile(cand) and os.path.abspath(cand).lower() != cur:
            return cand
    return None


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        from lanshare.cli import main as cli_main
        return cli_main(sys.argv[2:])
    try:
        from lanshare.gui.main_window import run_gui
    except ImportError as exc:  # PySide6 missing in current Python
        if os.environ.get("LANSHARE_REEXEC") != "1":
            alt = _fallback_venv_python()
            if alt:
                env = dict(os.environ, LANSHARE_REEXEC="1")
                return subprocess.call([alt, os.path.abspath(__file__), *sys.argv[1:]], env=env)
        print("PySide6 is not installed.\nRun:  python -m pip install -r requirements.txt\n\n", exc)
        return 1
    return run_gui(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
