"""Open interactive HTML figures in a real browser (Windows + WSL).

Matplotlib Agg cannot show clickable windows under WSL; Plotly HTML in the
browser always can.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path


def open_html(path: Path, *, block: bool = True) -> Path:
    """Open ``path`` in the default browser. Optionally wait for Enter."""
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"HTML figure not found: {path}")

    uri = path.as_uri()
    opened = False

    # WSL: prefer Windows browser via explorer.exe / wslview
    if _is_wsl():
        win_path = _wsl_to_windows_path(path)
        if win_path:
            for cmd in (
                ["cmd.exe", "/c", "start", "", win_path],
                ["explorer.exe", win_path],
                ["wslview", uri],
            ):
                try:
                    subprocess.Popen(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    opened = True
                    break
                except OSError:
                    continue

    if not opened:
        # Native Windows / macOS / Linux with a GUI browser
        opened = webbrowser.open(uri)

    if not opened and shutil.which("xdg-open"):
        try:
            subprocess.Popen(
                ["xdg-open", str(path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            opened = True
        except OSError:
            opened = False

    print(f"Interactive figure: {path}")
    if not opened:
        print("Could not auto-open a browser; open the path above manually.")

    if block:
        try:
            input("Press Enter here when you are done with the interactive figure...")
        except EOFError:
            pass
    return path


def _is_wsl() -> bool:
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8").lower()
    except OSError:
        return False


def _wsl_to_windows_path(path: Path) -> str | None:
    """Convert /mnt/c/... -> C:\\... when possible."""
    try:
        completed = subprocess.run(
            ["wslpath", "-w", str(path)],
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode == 0:
            converted = completed.stdout.strip()
            if converted:
                return converted
    except OSError:
        pass

    parts = path.as_posix()
    if parts.startswith("/mnt/") and len(parts) > 6 and parts[5] == "/":
        drive = parts[5].upper()
        rest = parts[7:].replace("/", "\\")
        return f"{drive}:\\{rest}"
    return None


def suggest_browser_hint() -> str:
    if sys.platform.startswith("win") or _is_wsl():
        return "Plots open in your browser (click / zoom / pan)."
    return "Plots open in your browser for full interactivity."
