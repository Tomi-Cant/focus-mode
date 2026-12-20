"""Day-buffered SQLite writes for Focused Up user settings."""
import json
import logging
import os
import sqlite3
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path

from db import db


BAN_CHANGES_APPLY_IMMEDIATELY = True

ALLOWED_TABLES = {"app_settings", "ban_rules", "suggestions"}
_MIRROR = {}
_LOCK = threading.Lock()

BAN_RULE_COLUMNS = [
    "name",
    "programs",
    "start_time",
    "end_time",
    "days",
    "productive",
    "select_type",
    "allowed_hours",
    "time_left",
    "on_finish",
    "enabled",
    "on_start",
    "converted",
    "warning_times",
]

# Column that identifies a row in each buffered table.
TABLE_KEYS = {"ban_rules": "name", "app_settings": "process_name", "suggestions": "id"}
LIST_COLUMNS = ("programs", "productive", "days", "warning_times", "converted")


def get_database_path():
    return Path(os.environ.get("LOCALAPPDATA", ".")) / "Focused Up" / "usage.db"


def _log_path():
    return Path(os.environ.get("LOCALAPPDATA", ".")) / "Focused Up" / "log.txt"


def _log(message):
    try:
        _log_path().parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=str(_log_path()),
            level=logging.ERROR,
            format="%(asctime)s %(levelname)s %(message)s",
        )
        logging.error(message)
    except Exception as error:
        print("Unable to write crash log:", error)


def _connect(database_path=None):
    path = Path(database_path) if database_path else get_database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_buffer(database_path=None):
    with closing(_connect(database_path)) as connection, connection:
        db.ensure_pending_changes(connection)


def _encode_json_fields(payload):
    encoded = dict(payload)
    for col in LIST_COLUMNS:
        if col in encoded and not isinstance(encoded[col], str):
            encoded[col] = json.dumps(encoded[col], ensure_ascii=False, separators=(",", ":"))
    for col in ("on_start", "on_finish"):
        if isinstance(encoded.get(col), dict):
            encoded[col] = json.dumps(encoded[col], ensure_ascii=False, separators=(",", ":"))
    return encoded


def _pending_payload(row):
    """Return the fields a queued row writes to its target table."""
    row = dict(row)
    if row.get("table_name", "ban_rules") == "ban_rules":
        return {
            column: row[column]
            for column in BAN_RULE_COLUMNS
            if row.get(column) is not None
        }
    payload = _decode_pending_value(row.get("payload_json") or "{}")
    return payload if isinstance(payload, dict) else {}


def load_pending_into_memory(database_path=None):
    init_buffer(database_path)
    with _LOCK:
        _MIRROR.clear()
        with closing(_connect(database_path)) as connection:
            rows = connection.execute(
                """
                SELECT * FROM pending_changes
                WHERE op IN ('replace', 'set', 'delete')
                ORDER BY id
                """
            ).fetchall()
        for row in rows:
            _MIRROR[(row["table_name"], row["name"])] = {
                "op": "delete" if row["op"] == "delete" else "set",
                "payload": _pending_payload(row),
            }


def get_pending_changes(database_path=None, table_name="ban_rules"):
    """Return queued changes for one table in a stable, UI-friendly order."""
    init_buffer(database_path)
    with closing(_connect(database_path)) as connection:
        rows = connection.execute(
            "SELECT * FROM pending_changes WHERE table_name = ? ORDER BY id",
            (table_name,),
        ).fetchall()
    return [dict(row) for row in rows]


PENDING_CHANGE_FIELD_LABELS = {
    "enabled": "Status",
    "start_time": "Starts",
    "end_time": "Ends",
    "allowed_hours": "Allowed time",
    "days": "Active days",
    "programs": "Blocked programs",
    "productive": "Replacement programs/sites",
    "select_type": "Replacement mode",
    "on_start": "When started",
    "on_finish": "When finished",
    "warning_times": "Warnings",
    "converted": "Converted programs",
    "old_name": "Previous name",
}


def _decode_pending_value(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def _format_pending_field(field, value):
    value = _decode_pending_value(value)
    if field == "enabled":
        return "Enabled" if bool(value) else "Disabled"
    if field == "allowed_hours":
        return f"{value:g} hours" if isinstance(value, (int, float)) else str(value)
    if field in {"days", "programs", "productive", "converted", "warning_times"}:
        if isinstance(value, list):
            if field == "days":
                normalized_days = {
                    str(day).strip().casefold()
                    for day in value
                }
                weekdays = {
                    "monday",
                    "tuesday",
                    "wednesday",
                    "thursday",
                    "friday",
                }
                weekends = {"saturday", "sunday"}
                all_days = weekdays | weekends
                if normalized_days == all_days:
                    return "Every day"
                if normalized_days == weekdays:
                    return "Weekdays"
                if normalized_days == weekends:
                    return "Weekends"
            if field == "warning_times":
                warning_values = [
                    str(item // 60) if isinstance(item, int) else str(item)
                    for item in value
                ]
                return f"{', '.join(warning_values)} min(s)"
            return ", ".join(str(item) for item in value) or "None"
        return str(value)
    if field == "on_start":
        return "Nothing" if value in (0, None) else str(value)
    if field == "on_finish":
        return {
            0: "Nothing",
            1: "Shutdown PC",
            2: "Sleep PC",
        }.get(value, str(value))
    return str(value)


def get_pending_change_details(change):
    """Return labeled fields for a readable Pending Changes card."""
    details = []
    ignored = {
        "id",
        "name",
        "key",
        "op",
        "table_name",
        "ts",
        "payload_json",
        "convertted",
        "warning_tiimes",
    }

    payload = change.get("payload_json")
    if payload:
        decoded_payload = _decode_pending_value(payload)
        if isinstance(decoded_payload, dict):
            change = {**change, **decoded_payload}

    operation = change.get("op")
    for field, label in PENDING_CHANGE_FIELD_LABELS.items():
        if operation in {"add", "remove"} and field == "programs":
            continue
        value = change.get(field)
        if value in (None, "", "[]", "{}"):
            continue
        details.append((label, _format_pending_field(field, value)))

    if operation in {"add", "remove"}:
        programs = _decode_pending_value(change.get("programs"))
        if isinstance(programs, list) and programs:
            prefix = "+" if operation == "add" else "-"
            details.append(
                (
                    "Added programs" if operation == "add" else "Removed programs",
                    f"{prefix}({', '.join(str(program) for program in programs)})",
                )
            )
    return details


def format_pending_change(change):
    """Return a readable fallback summary for non-UI callers."""
    name = change.get("name") or change.get("key") or "Unnamed change"
    operation = change.get("op") or "set"
    details = get_pending_change_details(change)
    summary = f"{name} — {operation}"
    if details:
        summary += ": " + ", ".join(f"{label}: {value}" for label, value in details)
    return summary


def update_pending_change(change_id, payload, database_path=None):
    """Update a queued change after the user revises it in the UI."""
    init_buffer(database_path)
    payload = _encode_json_fields(payload)
    with _LOCK:
        with closing(_connect(database_path)) as connection:
            columns = set(_row_columns(connection, "pending_changes"))
            editable_columns = [
                column
                for column in payload
                if column in columns
                and column not in {"id", "op", "table_name", "payload_json"}
            ]
            if not editable_columns:
                return False
            assignments = ", ".join(
                f"{column} = ?" for column in editable_columns
            )
            values = [payload[column] for column in editable_columns]
            cursor = connection.execute(
                f"UPDATE pending_changes SET {assignments} WHERE id = ?",
                (*values, change_id),
            )
            connection.commit()
            return cursor.rowcount == 1


def delete_pending_change(change_id, database_path=None):
    """Remove one queued change selected in the Pending Changes UI."""
    init_buffer(database_path)
    with _LOCK:
        with closing(_connect(database_path)) as connection:
            cursor = connection.execute(
                "DELETE FROM pending_changes WHERE id = ?",
                (change_id,),
            )
            connection.commit()
            return cursor.rowcount == 1


def queue_change(table_name="ban_rules", op="set", key=None, payload=None, database_path=None):
    """Queue a set/delete of one row in a buffered table until the next rollover."""
    if table_name not in ALLOWED_TABLES:
        raise ValueError("Unknown buffered table: %s" % table_name)
    if op not in ("set", "delete"):
        raise ValueError("Unknown buffered op: %s" % op)
    payload = dict(payload or {})
    if key is None:
        key = payload.get(TABLE_KEYS[table_name], payload.get("name"))
    if key is None:
        raise ValueError("A key is required to queue a %s change" % table_name)
    key = str(key)

    init_buffer(database_path)

    with _LOCK:
        with closing(_connect(database_path)) as connection, connection:
            existing = connection.execute(
                """
                SELECT * FROM pending_changes
                WHERE table_name = ? AND name = ? AND op IN ('replace', 'set', 'delete')
                ORDER BY id DESC LIMIT 1
                """,
                (table_name, key),
            ).fetchone()
            if op == "set" and existing is not None and existing["op"] != "delete":
                payload = {**_pending_payload(existing), **payload}
            connection.execute(
                """
                DELETE FROM pending_changes
                WHERE table_name = ? AND name = ? AND op IN ('replace', 'set', 'delete')
                """,
                (table_name, key),
            )

            row = {"table_name": table_name, "name": key}
            if op == "delete":
                row["op"] = "delete"
            elif table_name == "ban_rules":
                row["op"] = "replace"
                encoded = _encode_json_fields(payload)
                row.update({
                    column: encoded[column]
                    for column in BAN_RULE_COLUMNS
                    if column in encoded and column != "name"
                })
            else:
                row["op"] = "set"
                row["payload_json"] = json.dumps(
                    payload, ensure_ascii=False, separators=(",", ":")
                )
            connection.execute(
                "INSERT INTO pending_changes (%s) VALUES (%s)"
                % (", ".join(row), ", ".join("?" for _ in row)),
                tuple(row.values()),
            )

        _MIRROR[(table_name, key)] = {
            "op": op,
            "payload": {} if op == "delete" else payload,
        }


def _real_row(table_name, key, database_path=None):
    key_column = TABLE_KEYS[table_name]
    with closing(_connect(database_path)) as connection:
        if not _row_columns(connection, table_name):
            return None
        row = connection.execute(
            "SELECT * FROM %s WHERE %s = ?" % (table_name, key_column),
            (key,),
        ).fetchone()
    return dict(row) if row else None


def _overlay(table_name, key, database_path=None):
    key = str(key)
    with _LOCK:
        pending = _MIRROR.get((table_name, key))

    if pending and pending["op"] == "delete":
        return None

    real = _real_row(table_name, key, database_path) or {}
    if pending:
        real.update(pending["payload"])
    return real or None


def get_ban_rule(name, database_path=None):
    return _overlay("ban_rules", name, database_path)


def _last_run_date(database_path=None):
    with closing(_connect(database_path)) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS app_config (
                source TEXT NOT NULL,
                config_key TEXT NOT NULL,
                value_json TEXT NOT NULL,
                PRIMARY KEY (source, config_key)
            )
            """
        )
        row = connection.execute(
            """
            SELECT value_json FROM app_config
            WHERE source = 'manual_buffer' AND config_key = 'last_run_date'
            """
        ).fetchone()
    if row is None:
        return None
    try:
        return json.loads(row["value_json"])
    except json.JSONDecodeError:
        return None


def _set_last_run_date(date, database_path=None):
    with closing(_connect(database_path)) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS app_config (
                source TEXT NOT NULL,
                config_key TEXT NOT NULL,
                value_json TEXT NOT NULL,
                PRIMARY KEY (source, config_key)
            )
            """
        )
        connection.execute(
            """
            INSERT INTO app_config (source, config_key, value_json)
            VALUES ('manual_buffer', 'last_run_date', ?)
            ON CONFLICT(source, config_key) DO UPDATE
                SET value_json = excluded.value_json
            """,
            (json.dumps(date),),
        )
        connection.commit()


def check_day_rollover(database_path=None):
    today = datetime.now().date().isoformat()
    previous = _last_run_date(database_path)
    if previous is None or previous != today:
        if flush_pending(database_path):
            _set_last_run_date(today, database_path)


def _row_columns(connection, table_name):
    rows = connection.execute("PRAGMA table_info(%s)" % table_name).fetchall()
    return [row["name"] for row in rows]


def _apply_change(connection, target_table, key, payload):
    """Upsert one row of target_table identified by its key column."""
    key_column = TABLE_KEYS[target_table]
    columns = _row_columns(connection, target_table)
    payload = {
        column: value
        for column, value in payload.items()
        if column in columns and column != "id" and value is not None
    }
    payload[key_column] = key

    fields = list(payload)
    values = [payload[c] for c in fields]
    placeholders = ",".join("?" for _ in fields)
    updates = ",".join("%s = excluded.%s" % (c, c) for c in fields if c != key_column)

    sql = """
    INSERT INTO %s (%s) VALUES (%s)
    ON CONFLICT(%s) DO UPDATE SET %s
    """ % (
        target_table,
        ",".join(fields),
        placeholders,
        key_column,
        updates or "%s = excluded.%s" % (key_column, key_column),
    )

    connection.execute(sql, values)


def _merge_rule_lists(connection, current, payload, op):
    """Add or remove list items (programs, days, ...) on an existing schedule."""
    updates = {}
    for column in LIST_COLUMNS:
        items = _decode_pending_value(payload.get(column))
        if not isinstance(items, list):
            continue
        existing = _decode_pending_value(current[column])
        existing = existing if isinstance(existing, list) else []
        if op == "add":
            merged = existing + [item for item in items if item not in existing]
        else:
            merged = [item for item in existing if item not in items]
        updates[column] = json.dumps(merged, ensure_ascii=False, separators=(",", ":"))
    if updates:
        connection.execute(
            "UPDATE ban_rules SET %s WHERE name = ?"
            % ", ".join("%s = ?" % column for column in updates),
            (*updates.values(), current["name"]),
        )


def _apply_pending_row(connection, row):
    table_name, op, key = row["table_name"], row["op"], row["name"]
    if op == "delete":
        connection.execute(
            "DELETE FROM %s WHERE %s = ?" % (table_name, TABLE_KEYS[table_name]),
            (key,),
        )
        return

    payload = _pending_payload(row)
    if table_name == "suggestions":
        columns = set(_row_columns(connection, "suggestions"))
        fields = [c for c in payload if c in columns and c != "id"]
        if fields:
            connection.execute(
                "UPDATE suggestions SET %s WHERE id = ?"
                % ", ".join("%s = ?" % c for c in fields),
                (*[payload[c] for c in fields], key),
            )
        return
    if table_name == "app_settings":
        _apply_change(connection, "app_settings", key, payload)
        return

    if op in ("add", "remove"):
        current = connection.execute(
            "SELECT * FROM ban_rules WHERE name = ?", (key,)
        ).fetchone()
        if current is not None:
            _merge_rule_lists(connection, current, payload, op)
            return
        if op == "remove":
            return
    _apply_change(connection, "ban_rules", key, payload)
    old_name = row["old_name"]
    if old_name and old_name != key:
        connection.execute("DELETE FROM ban_rules WHERE name = ?", (old_name,))


def flush_pending(database_path=None, table_names=None):
    """Apply queued changes; failed ones stay queued for the next rollover."""
    init_buffer(database_path)
    with _LOCK:
        with closing(_connect(database_path)) as connection:
            query = "SELECT * FROM pending_changes"
            params = ()
            if table_names:
                params = tuple(table_names)
                query += " WHERE table_name IN (%s)" % ",".join("?" for _ in params)
            rows = connection.execute(query + " ORDER BY id", params).fetchall()
            if not rows:
                return True

            applied = []
            try:
                connection.execute("BEGIN IMMEDIATE")
                for row in rows:
                    savepoint = "pending_%d" % row["id"]
                    connection.execute("SAVEPOINT %s" % savepoint)
                    try:
                        _apply_pending_row(connection, row)
                    except Exception as error:
                        connection.execute("ROLLBACK TO %s" % savepoint)
                        connection.execute("RELEASE %s" % savepoint)
                        _log(
                            "Buffered change failed for %s=%s error=%s"
                            % (row["table_name"], row["name"], error)
                        )
                        continue
                    connection.execute(
                        "DELETE FROM pending_changes WHERE id = ?", (row["id"],)
                    )
                    connection.execute("RELEASE %s" % savepoint)
                    applied.append((row["table_name"], row["name"]))

                connection.commit()
            except Exception as error:
                connection.rollback()
                _log("Buffered transaction failed: %s" % error)
                return False

        for key in applied:
            _MIRROR.pop(key, None)

    return True


def get_app_setting(process_name, database_path=None):
    normalized_name = str(process_name).strip().casefold()
    setting = _overlay("app_settings", normalized_name, database_path)
    return setting if setting is not None else {
        "process_name": normalized_name,
        "category": "uncategorized",
        "excluded": 0,
        "snooze_until": None,
    }
def load_effective_time_groups(database_path=None):
    """Load schedules from SQLite, overlaying buffered ban-rule edits."""
    from db import db

    groups = db.load_blacklist()
    with _LOCK:
        pending_groups = {
            key: value
            for (table_name, key), value in _MIRROR.items()
            if table_name == "ban_rules"
        }
    for key, pending in pending_groups.items():
        if pending["op"] == "delete":
            groups.pop(key, None)
            continue
        payload = dict(pending["payload"])
        if "time_group_json" in payload:
            groups[key] = json.loads(payload["time_group_json"])
        else:
            groups[key] = {**groups.get(key, {}), **payload}
    return groups

if __name__ == "__main__":
    load_pending_into_memory()
    print("Manual buffer initialized successfully with updated pending_changes schema.")