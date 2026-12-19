"""Per-user storage locations, following the XDG base directory spec."""

import os
from pathlib import Path

APP_FOLDER_NAME = "Focused Up"


def get_data_dir():
    base_dir = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return Path(base_dir) / APP_FOLDER_NAME


def get_database_path():
    return get_data_dir() / "usage.db"
