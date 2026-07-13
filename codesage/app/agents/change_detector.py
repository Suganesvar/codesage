"""
Change Detector (FR-11, FR-12, NFR-10): on repo re-submission, figures
out exactly what changed and what that change might affect - without
requiring a full re-index or full KT regeneration.

Impact mapping traces the symbol graph's `imports`/`calls` edges
(dependency-aware, per NFR-10), not just the literally-changed file, so
a change in a widely-imported utility module correctly flags its
dependents too.
"""
from app.config import settings
from app.ingestion.manifest import diff_manifest, update_manifest
from app.ingestion.symbol_graph import find_dependents
from app.memory.store import flag_stale_answers

# Which KT sections care about which kind of evidence - used to decide
# which sections need regeneration when specific files change.
SECTION_RELEVANCE = {
    "technical": lambda path: True,  # any code change is potentially architecture-relevant
    "data": lambda path: True,       # conservative default; refined by model-file detection in v2
    "business": lambda path: path.lower().endswith((".md", ".rst")),
    "security": lambda path: True,
}


def detect_changes(repo_id: str, current_files: dict[str, str]) -> dict:
    """current_files: {rel_path: redacted_content}"""
    return diff_manifest(repo_id, current_files)


def map_impact(symbol_graph, changed_paths: list[str]) -> dict:
    """
    Returns:
        {
            "directly_changed": [...],
            "transitively_affected": [...],   # files that import a changed file
            "affected_kt_sections": [...],     # which lens sections should regenerate
        }
    """
    transitively_affected = set()
    for path in changed_paths:
        transitively_affected.update(find_dependents(symbol_graph, path, max_hops=settings.impact_trace_max_hops))
    transitively_affected -= set(changed_paths)

    all_affected = list(changed_paths) + list(transitively_affected)
    affected_sections = set()
    for path in all_affected:
        for section, relevance_fn in SECTION_RELEVANCE.items():
            if relevance_fn(path):
                affected_sections.add(section)

    return {
        "directly_changed": changed_paths,
        "transitively_affected": list(transitively_affected),
        "affected_kt_sections": list(affected_sections),
    }


def run_change_detection_cycle(repo_id: str, current_files: dict[str, str], symbol_graph) -> dict:
    """
    Full cycle: diff manifest -> map impact -> flag stale chat answers ->
    update manifest to the new state. This is what a re-submit/poll
    trigger calls.
    """
    diff = detect_changes(repo_id, current_files)
    changed_paths = diff["added"] + diff["modified"] + diff["removed"]

    if not changed_paths:
        return {"changed": False, "diff": diff}

    impact = map_impact(symbol_graph, [p for p in changed_paths if p not in diff["removed"]])
    stale_count = flag_stale_answers(repo_id, changed_paths)
    update_manifest(repo_id, current_files)

    return {
        "changed": True,
        "diff": diff,
        "impact": impact,
        "stale_answers_flagged": stale_count,
    }
