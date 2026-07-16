"""
Chunking: converts a redacted, parsed file into retrieval-ready chunks.

For code files, chunks are function/class-scoped where possible (a
function's full body is one chunk) rather than fixed-size windows - this
keeps retrieved context semantically coherent (a chunk boundary never
splits a function in half). Oversized functions (FR-6b) get split with
overlap like a normal document chunker.

For doc files (README, etc.), falls back to heading-based chunking
(same pattern used in the Sentinel project for markdown).
"""
from app.config import settings
from app.ingestion.parse_python import ParsedFile


def chunk_python_or_js_file(path: str, source_lines: list[str], parsed: ParsedFile) -> list[dict]:
    chunks = []
    all_functions = list(parsed.functions)
    for cls in getattr(parsed, "classes", []):
        all_functions.extend(getattr(cls, "methods", []))

    covered_lines = set()

    for fn in all_functions:
        start = max(0, fn.lineno - 1)
        end = min(len(source_lines), fn.end_lineno)
        body = "\n".join(source_lines[start:end])
        covered_lines.update(range(start, end))

        if len(body) <= settings.large_file_threshold_chars:
            chunks.append({
                "id": f"{path}::{fn.name}::chunk_0",
                "source": path,
                "symbol": fn.name,
                "text": body,
                "kind": "function",
            })
        else:
            # FR-6b: oversized function, split with overlap
            step = settings.chunk_size - settings.chunk_overlap
            for i, offset in enumerate(range(0, len(body), step)):
                chunks.append({
                    "id": f"{path}::{fn.name}::chunk_{i}",
                    "source": path,
                    "symbol": fn.name,
                    "text": body[offset: offset + settings.chunk_size],
                    "kind": "function_fragment",
                })

    # anything not covered by a function (module-level code, imports,
    # class docstrings) gets swept into fixed-size fallback chunks
    remaining_lines = [
        (i, line) for i, line in enumerate(source_lines) if i not in covered_lines
    ]
    if remaining_lines:
        remaining_text = "\n".join(line for _, line in remaining_lines)
        if remaining_text.strip():
            chunks.append({
                "id": f"{path}::module_level::chunk_0",
                "source": path,
                "symbol": None,
                "text": remaining_text,
                "kind": "module_level",
            })

    return chunks


def chunk_doc_file(path: str, text: str) -> list[dict]:
    """Heading-aware chunking for README/markdown files."""
    lines = text.split("\n")
    sections = []
    current_heading = "Introduction"
    current_lines = []

    for line in lines:
        if line.startswith("#"):
            if current_lines:
                sections.append((current_heading, "\n".join(current_lines).strip()))
            current_heading = line.lstrip("#").strip()
            current_lines = [line]
        else:
            current_lines.append(line)
    if current_lines:
        sections.append((current_heading, "\n".join(current_lines).strip()))

    chunks = []
    for i, (heading, section_text) in enumerate(sections):
        if not section_text:
            continue
        chunks.append({
            "id": f"{path}::doc_section_{i}",
            "source": path,
            "symbol": heading,
            "text": section_text[: settings.chunk_size],
            "kind": "doc_section",
        })
    return chunks


def naive_chunk(path: str, text: str) -> list[dict]:
    """
    Fallback for anything the parsers can't handle (NFR-3): fixed-size
    sliding window, no structural awareness. Used for unsupported
    languages and files that failed to parse.
    """
    step = settings.chunk_size - settings.chunk_overlap
    chunks = []
    for i, offset in enumerate(range(0, max(len(text), 1), step)):
        piece = text[offset: offset + settings.chunk_size]
        if piece.strip():
            chunks.append({
                "id": f"{path}::naive_chunk_{i}",
                "source": path,
                "symbol": None,
                "text": piece,
                "kind": "naive_fallback",
            })
    return chunks
