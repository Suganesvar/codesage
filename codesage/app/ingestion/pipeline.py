"""
Ingestion orchestrator: walks a cloned repo directory, and for every file
runs the pipeline in this STRICT order:

    read -> redact -> parse -> chunk

Redaction always runs before parsing/chunking (NFR-7) - this ordering is
enforced structurally by this function's control flow, not just by
convention. There is no code path in this module that lets raw,
unredacted content reach a chunk.

Returns everything downstream stages need: parsed files (for the symbol
graph), chunks (for the hybrid index), and a coverage report (which
files were parsed natively vs. fell back to naive chunking - feeds
FR-16's mixed-language degradation reporting).
"""
import os

from app.config import settings
from app.ingestion.redaction import redact
from app.ingestion.parse_python import parse_python_file, ParsedFile
from app.ingestion.parse_js import parse_js_file
from app.ingestion.chunker import chunk_python_or_js_file, chunk_doc_file, naive_chunk

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next"}


def _should_skip_dir(dirname: str) -> bool:
    return dirname in SKIP_DIRS or dirname.startswith(".")


def walk_repo_files(repo_root: str) -> list[str]:
    paths = []
    for root, dirs, files in os.walk(repo_root):
        dirs[:] = [d for d in dirs if not _should_skip_dir(d)]
        for fname in files:
            full_path = os.path.join(root, fname)
            if os.path.getsize(full_path) > settings.max_file_size_bytes:
                continue
            paths.append(full_path)
    return paths


def ingest_repository(repo_root: str) -> dict:
    """
    Returns:
        {
            "parsed_files": {rel_path: ParsedFile},   # python/js only
            "chunks": [...],                            # ready for indexing
            "redaction_report": {rel_path: match_count},
            "coverage_report": {rel_path: "native" | "naive_fallback"},
            "raw_files": {rel_path: redacted_text},      # for manifest hashing
        }
    """
    parsed_files: dict[str, ParsedFile] = {}
    all_chunks = []
    redaction_report = {}
    coverage_report = {}
    raw_files = {}

    for full_path in walk_repo_files(repo_root):
        rel_path = os.path.relpath(full_path, repo_root)

        try:
            with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                raw_content = f.read()
        except Exception:
            continue

        # --- STEP 1: redact (always first, no exceptions) ---
        redaction_result = redact(raw_content)
        safe_content = redaction_result["redacted_text"]
        redaction_report[rel_path] = redaction_result["match_count"]
        raw_files[rel_path] = safe_content

        source_lines = safe_content.split("\n")
        ext = os.path.splitext(rel_path)[1]

        # --- STEP 2: parse (only ever operates on `safe_content`) ---
        if ext in settings.python_extensions:
            parsed = parse_python_file(rel_path, safe_content)
            if parsed.parse_error is None:
                parsed_files[rel_path] = parsed
                all_chunks.extend(chunk_python_or_js_file(rel_path, source_lines, parsed))
                coverage_report[rel_path] = "native"
            else:
                all_chunks.extend(naive_chunk(rel_path, safe_content))
                coverage_report[rel_path] = "naive_fallback"

        elif ext in settings.js_extensions:
            parsed = parse_js_file(rel_path, safe_content)
            parsed_files[rel_path] = parsed
            all_chunks.extend(chunk_python_or_js_file(rel_path, source_lines, parsed))
            coverage_report[rel_path] = "native" if parsed.parse_error is None else "naive_fallback"

        elif ext in settings.doc_extensions:
            all_chunks.extend(chunk_doc_file(rel_path, safe_content))
            coverage_report[rel_path] = "doc"

        else:
            # unsupported language/file type (NFR-3): naive fallback,
            # never skipped entirely
            all_chunks.extend(naive_chunk(rel_path, safe_content))
            coverage_report[rel_path] = "naive_fallback"

    return {
        "parsed_files": parsed_files,
        "chunks": all_chunks,
        "redaction_report": redaction_report,
        "coverage_report": coverage_report,
        "raw_files": raw_files,
    }
