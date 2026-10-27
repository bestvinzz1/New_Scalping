"""Persistent UI preferences for the Streamlit monitor."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from core.database import DATABASE_FILE


def _connect(database_file=None):
    path = Path(database_file) if database_file else DATABASE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    connection.execute("PRAGMA busy_timeout=5000")
    connection.execute("""
        CREATE TABLE IF NOT EXISTS monitor_column_presets (
            name TEXT PRIMARY KEY,
            columns_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    return connection


def load_column_presets(database_file=None):
    connection = _connect(database_file)
    try:
        rows = connection.execute(
            "SELECT name, columns_json FROM monitor_column_presets ORDER BY name"
        ).fetchall()
        presets = {}
        for name, columns_json in rows:
            try:
                columns = json.loads(columns_json)
            except (TypeError, json.JSONDecodeError):
                continue
            if isinstance(columns, list) and all(isinstance(column, str) for column in columns):
                presets[name] = columns
        return presets
    finally:
        connection.close()


def save_column_preset(name, columns, database_file=None):
    clean_name = str(name).strip()
    clean_columns = list(dict.fromkeys(
        str(column) for column in columns if isinstance(column, str)
    ))
    if not clean_name or not clean_columns:
        raise ValueError("Preset name and at least one column are required.")

    connection = _connect(database_file)
    try:
        connection.execute("""
            INSERT INTO monitor_column_presets (name, columns_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                columns_json=excluded.columns_json,
                updated_at=excluded.updated_at
        """, (
            clean_name,
            json.dumps(clean_columns, ensure_ascii=False),
            datetime.now().astimezone().isoformat(timespec="seconds"),
        ))
        connection.commit()
    finally:
        connection.close()


def delete_column_preset(name, database_file=None):
    connection = _connect(database_file)
    try:
        connection.execute("DELETE FROM monitor_column_presets WHERE name=?", (str(name),))
        connection.commit()
    finally:
        connection.close()
