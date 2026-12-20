"""Tkinter UI for reviewing generated Focused Up suggestions."""

import os
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from db import manual_buffer
from db.manual_buffer import queue_change


_shown_dates = set()

def _capitalize_name(name):
    return " ".join(
        part[:1].upper() + part[1:].lower() if part else ""
        for part in str(name).strip().split()
        if part
    )


def humanize_application_name(process_name):
    normalized_name = str(process_name).strip().casefold()
    name = normalized_name
    if name.endswith(".exe"):
        name = name[:-4]

    name = re.sub(r"[._-]+", " ", name).strip()
    words = name.split()
    if len(words) > 1 and words[-1] in {"windows", "win64", "win32"}:
        words.pop()

    return _capitalize_name(" ".join(words))


def application_display_name(process_name, database_path=None):
    normalized_name = str(process_name).strip().casefold()
    database_path = Path(database_path) if database_path else get_database_path()

    try:
        with closing(sqlite3.connect(database_path)) as connection:
            row = connection.execute(
                """
                SELECT display_name
                FROM app_names
                WHERE process_name = ?
                """,
                (normalized_name,),
            ).fetchone()
    except sqlite3.OperationalError:
        row = None
    if row and row[0]:
        return humanize_application_name(str(row[0]).strip())

    display_name = None
    if display_name is None:
        try:
            import psutil

            for process in psutil.process_iter(["name", "exe"]):
                info = process.info
                if str(info.get("name") or "").casefold() != normalized_name:
                    continue
                executable = info.get("exe")
                if executable:
                    try:
                        import win32api

                        display_name = win32api.GetFileVersionInfo(
                            executable,
                            "\\StringFileInfo\\040904b0\\FileDescription",
                        )
                    except Exception:
                        display_name = None
                if display_name:
                    break
        except Exception:
            pass

    display_name = str(display_name or normalized_name.removesuffix(".exe")).strip()
    if display_name:
        display_name = humanize_application_name(display_name)
    try:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(database_path)) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS app_names (
                    process_name TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    updated_ts TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO app_names (process_name, display_name, updated_ts)
                VALUES (?, ?, ?)
                ON CONFLICT(process_name) DO UPDATE SET
                    display_name = excluded.display_name,
                    updated_ts = excluded.updated_ts
                """,
                (
                    normalized_name,
                    display_name,
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                ),
            )
            connection.commit()
    except sqlite3.Error:
        pass
    return display_name or normalized_name


def get_database_path():
    return Path(os.environ["LOCALAPPDATA"]) / "Focused Up" / "usage.db"


def is_fullscreen_foreground():
    """Return True when the foreground window fills the primary display."""
    try:
        import win32api
        import win32gui

        window = win32gui.GetForegroundWindow()
        left, top, right, bottom = win32gui.GetWindowRect(window)
        monitor_info = win32api.GetMonitorInfo(win32api.MonitorFromWindow(window))
        work_area = monitor_info["Work"]
        monitor = monitor_info["Monitor"]
        fills_monitor = (left, top, right, bottom) == monitor
        return fills_monitor and (left, top, right, bottom) != work_area
    except Exception:
        # Window APIs are unavailable in test hosts and headless builds; this only
        # prevents opening a dialog instead of risking a crash in the UI loop.
        return False


def _pending_suggestions(database_path=None):
    database_path = Path(database_path) if database_path else get_database_path()
    today = datetime.now().date().isoformat()
    with closing(sqlite3.connect(database_path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT id, ts, process_name, type, features_json, outcome, ignore_until
            FROM suggestions
            WHERE substr(ts, 1, 10) = ? AND outcome = 'pending'
                AND (ignore_until IS NULL OR ignore_until <= ?)
            ORDER BY id DESC
            """,
            (today, datetime.now(timezone.utc).isoformat(timespec="seconds")),
        ).fetchall()
    return [dict(row) for row in rows]


def set_suggestion_outcome(suggestion, outcome, database_path=None):
    """Record an outcome and snooze the process for a three-day ignore."""
    if outcome not in {"accepted", "dismissed", "snoozed"}:
        raise ValueError("Invalid suggestion outcome: %s" % outcome)

    ignore_until = None
    if outcome == "snoozed":
        ignore_until = (
            datetime.now(timezone.utc) + timedelta(days=3)
        ).isoformat(timespec="seconds")
    queue_change(
        "suggestions",
        "delete" if outcome == "accepted" else "set",
        suggestion["id"],
        None if outcome == "accepted" else {
            "outcome": outcome,
            "ignore_until": ignore_until,
        },
        database_path=database_path,
    )
    if outcome == "snoozed":
        queue_change(
            "app_settings",
            "set",
            suggestion["process_name"],
            {
                "process_name": suggestion["process_name"],
                "snooze_until": ignore_until,
            },
            database_path=database_path,
        )
    if outcome == "accepted":
        from calculations import anomaly_to_ban_rule
        try:
            
            anomaly_to_ban_rule.queue_from_suggestion(
                suggestion,
                display_name=application_display_name(
                    suggestion["process_name"], database_path
                ),
                database_path=database_path or get_database_path(),
            )
        except Exception as error:
            try:
                log = Path(database_path or get_database_path()).parent / "crash.log"
                with log.open("a", encoding="utf-8") as f:
                    f.write("queue_from_suggestion: %s\n" % error)
            except OSError:
                pass
        create_accepted_usage_limit(suggestion, database_path=database_path)
    # The suggestion leaves the list right away; schedule and app-setting
    # changes stay queued until the day rollover like every other edit.
    manual_buffer.flush_pending(database_path, table_names=("suggestions",))
        


def _peak_hour(features):
    histogram = features.get("time_of_day_histogram")
    if isinstance(histogram, dict):
        populated = [
            (int(hour), int(count))
            for hour, count in histogram.items()
            if str(hour).isdigit() and int(count) > 0
        ]
        if populated:
            return max(populated, key=lambda item: (item[1], -item[0]))[0]
    return 18


def _queued_or_saved_programs(rule_name, database_path=None):
    """Programs of the enabled pending or saved schedule with this name."""
    manual_buffer.init_buffer(database_path)
    path = database_path or get_database_path()
    with closing(sqlite3.connect(path)) as connection:
        try:
            if connection.execute(
                "SELECT 1 FROM pending_changes WHERE table_name = 'ban_rules' "
                "AND old_name = ?",
                (rule_name,),
            ).fetchone():
                return []  # being renamed away; its apps move with the new name
            row = connection.execute(
                "SELECT programs, enabled FROM pending_changes "
                "WHERE table_name = 'ban_rules' AND name = ? AND op = 'replace' "
                "ORDER BY id DESC LIMIT 1",
                (rule_name,),
            ).fetchone() or connection.execute(
                "SELECT programs, enabled FROM ban_rules WHERE name = ?",
                (rule_name,),
            ).fetchone()
        except sqlite3.OperationalError:
            return []
    if not row or not row[0] or row[1] == 0:
        return []
    try:
        return list(json.loads(row[0]))
    except (TypeError, json.JSONDecodeError):
        return []


def create_accepted_usage_limit(suggestion, database_path=None):
    """Create a buffered adaptive ban from an accepted app suggestion."""
    try:
        features = json.loads(suggestion.get("features_json") or "{}")
    except (TypeError, json.JSONDecodeError):
        features = {}

    process_name = str(suggestion.get("process_name") or "")
    category = str(features.get("category") or "other").casefold()
    if suggestion.get("type") == "category_time_window_ban":
        category = str(process_name or features.get("category") or "game").casefold()
    peak = _peak_hour(features)
    start_hour = peak
    end_hour = (peak + 2) % 24
    if end_hour == start_hour:
        end_hour = (start_hour + 1) % 24

    from calculations.bans import category_baseline

    try:
        baseline = category_baseline(category, database_path=database_path)
    except sqlite3.Error:
        baseline = None
    initial_allowance = max(15.0, round((float(baseline or 60.0) * 0.70) / 5) * 5)
    window_minutes = 120

    if initial_allowance >= window_minutes:
        return None

    from calculations.anomaly_to_ban_rule import (
        ALL_DAYS, ON_FINISH, ON_START, SELECT_TYPE, WARNING_TIMES,
    )

    name = "Auto: %s category limit" % category
    rule = {
        "name": name,
        "programs": list(dict.fromkeys(
            _queued_or_saved_programs(name, database_path)
            + list(features.get("processes") or [process_name])
        )),
        "start_time": "%02d:00" % start_hour,
        # Enforcement keeps a window within one day, so a late peak ends at midnight.
        "end_time": "%02d:00" % end_hour if end_hour > start_hour else "23:59",
        "days": ALL_DAYS,
        "productive": [],
        "select_type": SELECT_TYPE,
        "allowed_hours": initial_allowance / 60,
        "on_finish": ON_FINISH,
        "enabled": 1,
        "on_start": ON_START,
        "converted": [],
        "warning_times": WARNING_TIMES,
    }
    # time_left counts down in the same units as helper_funcs.full_allowance.
    rule["time_left"] = rule["allowed_hours"] * 7200
    queue_change("ban_rules", "set", rule["name"], rule, database_path=database_path)
    return {
        "category": category,
        "start_hour": start_hour,
        "end_hour": end_hour,
        "allowed_minutes": initial_allowance,
    }


def suggestion_text(suggestion):
    process_name = suggestion["process_name"]
    if suggestion["type"] == "category_time_window_ban":
        return "Would you like Focused Up to set a time-window ban for the game category?"
    return "Would you like Focused Up to help limit usage of %s?" % application_display_name(
        process_name
    )


def show_suggestion(parent=None, database_path=None, standalone=False):
    """Show at most one pending suggestion per local day when it is safe."""
    import tkinter as tk
    from tkinter import ttk

    database_path = Path(database_path) if database_path else get_database_path()
    today = datetime.now().date().isoformat()
    if today in _shown_dates or is_fullscreen_foreground():
        return False

    suggestions = _pending_suggestions(database_path)
    if not suggestions:
        return False
    suggestion = suggestions[0]

    if standalone:
        window = parent if parent is not None else tk.Tk()
        window.deiconify()
    else:
        window = tk.Toplevel(parent) if parent is not None else tk.Toplevel()
    window.title("Focus suggestion")
    if not standalone:
        window.transient(parent) if parent is not None else window.transient()
    window.grab_set()
    window.resizable(False, False)

    frame = ttk.Frame(window, padding=16)
    frame.grid(row=0, column=0, sticky="nsew")
    ttk.Label(frame, text=suggestion_text(suggestion), wraplength=360).grid(
        row=0, column=0, columnspan=3, pady=(0, 12)
    )

    def finish(outcome):
        set_suggestion_outcome(suggestion, outcome, database_path)
        window.destroy()

    ttk.Button(frame, text="Accept", command=lambda: finish("accepted")).grid(
        row=1, column=0, padx=4
    )
    ttk.Button(frame, text="Dismiss", command=lambda: finish("dismissed")).grid(
        row=1, column=1, padx=4
    )
    ttk.Button(frame, text="Ignore 3 days", command=lambda: finish("snoozed")).grid(
        row=1, column=2, padx=4
    )

    _shown_dates.add(today)
    window.update_idletasks()
    width = window.winfo_width()
    height = window.winfo_height()
    x = (window.winfo_screenwidth() - width) // 2
    y = (window.winfo_screenheight() - height) // 2
    window.geometry("+%d+%d" % (x, y))
    window.focus_set()
    return True


if __name__ == "__main__":
    import tkinter as tk

    root = tk.Tk()
    
    shown = show_suggestion(root, standalone=True)
    print("Suggestion shown:", shown, flush=True)
    if shown:
        root.mainloop()
    else:
        root.destroy()
