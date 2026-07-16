"""
Memory layer.

Session memory (FR-9): short-lived, per-conversation, for multi-turn
coherence. Kept simple (in-process dict) per the plan's v1 scoping
decision - no correction-feedback flywheel in v1 (see roadmap).

Repo memory (FR-10, FR-13): persistent Q&A history per repo, including
which files were cited by each answer, so the Change Detector can flag
answers as potentially outdated when a cited file changes.
"""
import json
import sqlite3
import uuid
from datetime import datetime, timezone

from app.config import settings

# --- Session memory: simple in-process store (per plan's v1 scoping) ---
_session_store: dict[str, list[dict]] = {}


def add_to_session(session_id: str, role: str, content: str) -> None:
    _session_store.setdefault(session_id, []).append({"role": role, "content": content})


def get_session_history(session_id: str, max_turns: int = 6) -> list[dict]:
    return _session_store.get(session_id, [])[-max_turns:]


def clear_session(session_id: str) -> None:
    _session_store.pop(session_id, None)


# --- Repo memory: persistent Q&A history with cited-file tracking ---
def _get_conn():
    conn = sqlite3.connect(settings.memory_db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS repo_qa_history (
            id TEXT PRIMARY KEY,
            repo_id TEXT,
            timestamp TEXT,
            question TEXT,
            answer TEXT,
            category TEXT,
            cited_files TEXT,
            is_stale INTEGER DEFAULT 0
        )
    """)
    return conn


def log_qa(repo_id: str, question: str, answer: str, category: str, cited_files: list[str]) -> str:
    entry_id = str(uuid.uuid4())[:8]
    conn = _get_conn()
    conn.execute(
        "INSERT INTO repo_qa_history (id, repo_id, timestamp, question, answer, category, cited_files, is_stale) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
        (entry_id, repo_id, datetime.now(timezone.utc).isoformat(), question, answer, category, json.dumps(cited_files)),
    )
    conn.commit()
    conn.close()
    return entry_id


def get_qa_history(repo_id: str, limit: int = 50) -> list[dict]:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT id, timestamp, question, answer, category, cited_files, is_stale "
        "FROM repo_qa_history WHERE repo_id = ? ORDER BY timestamp DESC LIMIT ?",
        (repo_id, limit),
    ).fetchall()
    conn.close()
    return [
        {
            "id": r[0], "timestamp": r[1], "question": r[2], "answer": r[3],
            "category": r[4], "cited_files": json.loads(r[5]), "is_stale": bool(r[6]),
        }
        for r in rows
    ]


def flag_stale_answers(repo_id: str, changed_files: list[str]) -> int:
    """
    FR-13: marks any past Q&A entry that cited one of the changed files
    as potentially outdated. Returns the count of entries flagged.
    """
    conn = _get_conn()
    rows = conn.execute(
        "SELECT id, cited_files FROM repo_qa_history WHERE repo_id = ? AND is_stale = 0", (repo_id,)
    ).fetchall()

    flagged = 0
    for entry_id, cited_files_json in rows:
        cited = json.loads(cited_files_json)
        if any(f in changed_files for f in cited):
            conn.execute("UPDATE repo_qa_history SET is_stale = 1 WHERE id = ?", (entry_id,))
            flagged += 1

    conn.commit()
    conn.close()
    return flagged
