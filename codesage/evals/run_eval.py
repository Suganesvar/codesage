"""
Eval runner (Section 9 of the project plan).

Splits metrics into two groups:
1. OFFLINE metrics - no LLM/API key required, deterministic, always run.
   (redaction recall, gap detection, coverage classification, symbol
   graph construction, diagram consistency)
2. LLM-DEPENDENT metrics - require GROQ_API_KEY, run only if available.
   (claim verifiability rate, chat answer accuracy, query classification
   accuracy)

Run: python -m evals.run_eval
"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import yaml

from app.ingestion.pipeline import ingest_repository
from app.ingestion.symbol_graph import build_symbol_graph
from app.agents.gap_detector import detect_gaps
from app.diagrams.mermaid_builder import build_dependency_diagram, diagram_matches_graph
from app.config import settings

CONFIG_FILE = os.path.join(os.path.dirname(__file__), "test_repos.yaml")
REPORT_FILE = os.path.join(os.path.dirname(__file__), "last_eval_report.json")


def run_offline_metrics(repo_config: dict) -> dict:
    path = repo_config["path"]
    expected = repo_config.get("expected", {})

    ingestion = ingest_repository(path)
    g = build_symbol_graph(ingestion["parsed_files"])
    gaps = detect_gaps(path, ingestion["parsed_files"])
    diagram = build_dependency_diagram(g)
    consistency = diagram_matches_graph(diagram, g)

    total_secrets_found = sum(ingestion["redaction_report"].values())
    secrets_recall_ok = None
    if "secrets_seeded" in expected:
        secrets_recall_ok = total_secrets_found >= expected["secrets_seeded"]

    readme_status_ok = None
    if "readme_status" in expected:
        readme_status_ok = gaps["readme"]["status"] == expected["readme_status"]

    return {
        "repo": repo_config["name"],
        "files_parsed": len(ingestion["parsed_files"]),
        "chunks_indexed": len(ingestion["chunks"]),
        "secrets_found": total_secrets_found,
        "secrets_recall_meets_expectation": secrets_recall_ok,
        "gap_report": gaps,
        "readme_status_matches_expectation": readme_status_ok,
        "symbol_graph_nodes": g.number_of_nodes(),
        "symbol_graph_edges": g.number_of_edges(),
        "diagram_consistent_with_graph": consistency["consistent"],
        "naive_fallback_file_count": sum(1 for v in ingestion["coverage_report"].values() if v == "naive_fallback"),
    }


def run_llm_dependent_metrics(repo_config: dict) -> dict | None:
    if not settings.groq_api_key:
        return None

    # Placeholder wiring point: once a GROQ_API_KEY is set, this is where
    # claim-verifiability-rate and chat-answer-accuracy checks would run
    # against hand-written QA pairs (Section 9.2 of the plan). Left as an
    # explicit extension point rather than faked, since running it
    # without a real key would produce meaningless numbers.
    return {"note": "GROQ_API_KEY detected - implement hand-written QA pair checks here per Section 9.2"}


def main():
    with open(CONFIG_FILE) as f:
        config = yaml.safe_load(f)

    print("=" * 60)
    print("CODESAGE EVAL RUN")
    print("=" * 60)
    print(f"GROQ_API_KEY set: {bool(settings.groq_api_key)}")
    print(f"LLM-dependent metrics will {'run' if settings.groq_api_key else 'be SKIPPED (no API key)'}\n")

    all_results = []
    for repo_config in config["test_repos"]:
        print(f"--- {repo_config['name']} ---")
        offline = run_offline_metrics(repo_config)
        llm = run_llm_dependent_metrics(repo_config)
        result = {"offline": offline, "llm_dependent": llm}
        all_results.append(result)

        print(f"  Files parsed: {offline['files_parsed']}")
        print(f"  Secrets found: {offline['secrets_found']} (expected >= {repo_config.get('expected', {}).get('secrets_seeded', 'n/a')})")
        print(f"  Secrets recall OK: {offline['secrets_recall_meets_expectation']}")
        print(f"  README status matches expectation: {offline['readme_status_matches_expectation']}")
        print(f"  Symbol graph: {offline['symbol_graph_nodes']} nodes, {offline['symbol_graph_edges']} edges")
        print(f"  Diagram consistent with graph: {offline['diagram_consistent_with_graph']}")
        print()

    with open(REPORT_FILE, "w") as f:
        json.dump(all_results, f, indent=2, default=str)
    print(f"Full report saved to {REPORT_FILE}")


if __name__ == "__main__":
    main()
