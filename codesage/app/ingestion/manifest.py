"""
Index manifest (FR-11, NFR-10): tracks a content hash + timestamp per
file so re-submitting a repository can detect exactly what changed,
without re-parsing/re-embedding everything.

This is the foundation the Change Detector builds on.
"""
import hashlib
import sqlite3
import time
from datetime import datetime, timezone

from app.config import settings


def _get_conn():
    conn = sqlite3.connect(settings.manifest_db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS manifest (
            repo_id TEXT,
            file_path TEXT,
            content_hash TEXT,
            last_indexed TEXT,
            PRIMARY KEY (repo_id, file_path)
        )
    """)
    return conn


def hash_content(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def get_manifest(repo_id: str) -> dict[str, str]:
    """Returns {file_path: content_hash} for the last indexed state."""
    conn = _get_conn()
    rows = conn.execute(
        "SELECT file_path, content_hash FROM manifest WHERE repo_id = ?", (repo_id,)
    ).fetchall()
    conn.close()
    return {path: h for path, h in rows}


def update_manifest(repo_id: str, files: dict[str, str]) -> None:
    """files: {file_path: content} - hashes and stores the current state."""
    conn = _get_conn()
    now = datetime.now(timezone.utc).isoformat()
    for path, content in files.items():
        conn.execute(
            "INSERT INTO manifest (repo_id, file_path, content_hash, last_indexed) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(repo_id, file_path) DO UPDATE SET content_hash=excluded.content_hash, "
            "last_indexed=excluded.last_indexed",
            (repo_id, path, hash_content(content), now),
        )
    conn.commit()
    conn.close()


def diff_manifest(repo_id: str, current_files: dict[str, str]) -> dict:
    """
    Compares current file contents against the stored manifest.
    Returns {"added": [...], "modified": [...], "removed": [...], "unchanged": [...]}
    """
    previous = get_manifest(repo_id)
    current_hashes = {path: hash_content(content) for path, content in current_files.items()}

    added = [p for p in current_hashes if p not in previous]
    removed = [p for p in previous if p not in current_hashes]
    modified = [
        p for p in current_hashes
        if p in previous and previous[p] != current_hashes[p]
    ]
    unchanged = [
        p for p in current_hashes
        if p in previous and previous[p] == current_hashes[p]
    ]

    return {"added": added, "modified": modified, "removed": removed, "unchanged": unchanged}
