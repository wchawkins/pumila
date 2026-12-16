"""SQLite storage for conversations and messages.

The database lives in the per-user data directory
(macOS: ~/Library/Application Support/pumila, Linux: ~/.local/share/pumila).
Set PUMILA_DATA_DIR to use a different folder, for example in tests. Before the rename it was
smolcoder's folder, which is still used while pumila's doesn't exist (config.app_dir).
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from platformdirs import user_data_dir

from .config import Config, app_dir, env


def data_dir() -> Path:
    override = env("DATA_DIR")
    return Path(override) if override else app_dir(user_data_dir)


def db_path() -> Path:
    return data_dir() / "chats.db"

CONV_FIELDS = ("title", "model", "system_prompt", "temperature", "num_ctx", "think")


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init() -> None:
    with _connect() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL DEFAULT 'New chat',
                model TEXT,
                system_prompt TEXT NOT NULL DEFAULT '',
                temperature REAL NOT NULL DEFAULT 0.7,
                num_ctx INTEGER NOT NULL DEFAULT 8192,
                think INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                thinking TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);
            """
        )


def _conv(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["think"] = bool(d["think"])
    return d


def list_conversations() -> list[dict]:
    with _connect() as c:
        rows = c.execute("SELECT * FROM conversations ORDER BY updated_at DESC").fetchall()
    return [_conv(r) for r in rows]


def create_conversation(model: str | None) -> dict:
    now = time.time()
    with _connect() as c:
        cur = c.execute(
            # The context the agent uses and the evals measure. The column's own default (8192) stays for
            # old databases: there are no migrations, and existing chats keep their setting.
            "INSERT INTO conversations (model, num_ctx, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (model, Config().num_ctx, now, now),
        )
        conv_id = cur.lastrowid
    return get_conversation(conv_id)


def get_conversation(conv_id: int) -> dict | None:
    with _connect() as c:
        return _conv(c.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone())


def update_conversation(conv_id: int, fields: dict, touch: bool = False) -> dict | None:
    fields = {k: v for k, v in fields.items() if k in CONV_FIELDS}
    if "think" in fields:
        fields["think"] = int(bool(fields["think"]))
    if touch:
        fields["updated_at"] = time.time()
    if fields:
        cols = ", ".join(f"{k} = ?" for k in fields)
        with _connect() as c:
            # Column names come only from the CONV_FIELDS allowlist above; values are parameters.
            c.execute(f"UPDATE conversations SET {cols} WHERE id = ?",  # noqa: S608
                      (*fields.values(), conv_id))
    return get_conversation(conv_id)


def delete_conversation(conv_id: int) -> None:
    with _connect() as c:
        c.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))


def get_messages(conv_id: int) -> list[dict]:
    with _connect() as c:
        rows = c.execute(
            "SELECT id, role, content, thinking, created_at FROM messages "
            "WHERE conversation_id = ? ORDER BY id",
            (conv_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def add_message(conv_id: int, role: str, content: str, thinking: str = "") -> int:
    now = time.time()
    with _connect() as c:
        cur = c.execute(
            "INSERT INTO messages (conversation_id, role, content, thinking, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (conv_id, role, content, thinking, now),
        )
        c.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conv_id))
        return cur.lastrowid
