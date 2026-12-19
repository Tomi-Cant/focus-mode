import sys
import tkinter as tk
from pathlib import Path
import os.path as paths


def get_icon_path():
    candidates = (
        Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        / "focused_up_logo.ico",
        Path(__file__).resolve().parent / "focused_up_logo.ico",
        Path.cwd() / "focused_up_logo.ico",
        Path(paths.abspath(paths.dirname(paths.dirname(sys.executable)))) / "focused_up_logo.ico",
        Path(__file__).resolve().parents[1] / "focused_up_logo.ico",
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def apply(window):
    if window is None:
        return False
    icon_path = get_icon_path()
    if icon_path is None:
        return False
    try:
        window.iconbitmap(default=str(icon_path))
        return True
    except (tk.TclError, OSError):
        pass
    png_path = icon_path.with_suffix(".png")
    if not png_path.is_file():
        return False
    try:
        # X11 window managers can't use .ico files, so fall back to a PNG copy.
        window._focused_up_icon = tk.PhotoImage(file=str(png_path))
        window.iconphoto(True, window._focused_up_icon)
        return True
    except (tk.TclError, OSError):
        return False
