"""Collect foreground and visible-window samples on Linux desktops."""

from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import fcntl
import shutil
import subprocess
import sqlite3
import time
from datetime import datetime, timezone
from contextlib import closing

import psutil

from helpers import paths
from helpers.window_to_process import enum_taskbar_windows, get_foreground_process


SAMPLE_INTERVAL_SECONDS = 10
GUI_SNAPSHOT_INTERVAL_SECONDS = 300
IDLE_SECONDS = 60
SAMPLER_LOCK_NAME = "sampler.lock"
HEARTBEAT_MAX_AGE_SECONDS = 180


def acquire_sampler_mutex(database_path=None):
    database_path = Path(database_path) if database_path else get_database_path()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(database_path.parent / SAMPLER_LOCK_NAME, "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def heartbeat(database_path=None):
    database_path = Path(database_path) if database_path else get_database_path()
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS sampler_heartbeat (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                ts TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO sampler_heartbeat (id, ts) VALUES (1, ?)
            ON CONFLICT(id) DO UPDATE SET ts = excluded.ts
            """,
            (timestamp,),
        )
        connection.commit()
    return timestamp

# Sampled product names use these executable basenames. Filtering every process
# at collection time keeps background noise out of both focused and open-app usage.
EXCLUDED_PROCESS_NAMES = {
    "applemusic.exe",
    "brave.exe",
    "brave",
    "brave-browser",
    "chrome.exe",
    "chrome",
    "google-chrome",
    "chromium.exe",
    "chromium",
    "chromium-browser",
    "firefox.exe",
    "firefox",
    "firefox-esr",
    "msedge.exe",
    "msedge",
    "microsoft-edge",
    "opera.exe",
    "opera",
    "operagx.exe",
    "safari.exe",
    "spotify.exe",
    "spotify",
    "vivaldi.exe",
    "vivaldi-bin",
}


def get_database_path():
    return paths.get_database_path()


def get_idle_seconds():
    """Return seconds since the last user input, or 0 when it can't be read."""
    if shutil.which("xprintidle") is None:
        return 0.0
    result = subprocess.run(
        ["xprintidle"], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        return 0.0
    return int(result.stdout.strip()) / 1000.0


def get_foreground_process_name():
    process = get_foreground_process()
    if process is None:
        return None

    try:
        process_name = process.name()
        if should_exclude_process(process_name):
            return None
        return process_name
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None


def should_exclude_process(process_name):
    if not process_name:
        return False
    return process_name.strip().casefold() in EXCLUDED_PROCESS_NAMES


def insert_sample(database_path, process_name, is_foreground, idle=False):
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute(
            """
            INSERT INTO samples (ts, process_name, is_foreground, idle)
            VALUES (?, ?, ?, ?)
            """,
            (timestamp, process_name, int(is_foreground), int(idle)),
        )
        connection.commit()


def sample_once(database_path=None, snapshot_gui=False, idle_threshold=IDLE_SECONDS):
    """Collect one foreground sample and optionally a visible-window snapshot."""
    database_path = Path(database_path) if database_path else get_database_path()
    try:
        idle_seconds = get_idle_seconds()
        if idle_seconds >= idle_threshold:
            return

        process_name = get_foreground_process_name()
        if process_name:
            insert_sample(database_path, process_name, True)

        if snapshot_gui:
            seen = set()
            for window in enum_taskbar_windows():
                name = window["name"]
                if name and not should_exclude_process(name) and name not in seen:
                    seen.add(name)
                    insert_sample(database_path, name, False)
    except Exception as error:
        log_path = database_path.parent / "crash.log"
        try:
            with log_path.open("a", encoding="utf-8") as log:
                log.write(
                    "%s sampler error: %s\n"
                    % (datetime.now(timezone.utc).isoformat(), error)
                )
        except OSError:
            pass


def run_sampler(database_path=None, sleep=time.sleep, idle_threshold=IDLE_SECONDS,
                 sample_interval=SAMPLE_INTERVAL_SECONDS):
    """Run until stopped by the process."""
    database_path = Path(database_path) if database_path else get_database_path()
    next_gui_snapshot = 0.0
    mutex = acquire_sampler_mutex(database_path)
    if mutex is None:
        return

    while True:
        now = time.monotonic()
        snapshot_gui = now >= next_gui_snapshot
        if snapshot_gui:
            next_gui_snapshot = now + GUI_SNAPSHOT_INTERVAL_SECONDS

        sample_once(database_path, snapshot_gui=snapshot_gui,
                    idle_threshold=idle_threshold)
        heartbeat(database_path)
        sleep(sample_interval)


if __name__ == "__main__":
    run_sampler()
