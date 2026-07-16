"""
LangGraph wiring for CodeSage's two primary flows:

  kt_graph:   ingest -> gap_detect -> generate lenses -> verify -> diagram -> assemble
  chat_graph: classify -> structural/conceptual -> answer -> log to memory

Kept as a thin wiring layer - the real logic lives in app/agents,
app/ingestion, app/diagrams, app/assembler, so those stay independently
testable (as demonstrated in the offline tests run during the build).
"""
from typing import TypedDict

from langgraph.graph import StateGraph, END

from app.ingestion.pipeline import ingest_repository
from app.ingestion.symbol_graph import build_symbol_graph
from app.ingestion.manifest import update_manifest
from app.retrieval.hybrid_search import index_chunks
from app.agents.gap_detector import detect_gaps
from app.agents.technical_agent import generate_technical_section
from app.agents.data_agent import generate_data_section
from app.agents.business_agent import generate_business_section
from app.agents.security_agent import detect_security_patterns
from app.agents.verifier import verify_section_claims
from app.diagrams.mermaid_builder import build_dependency_diagram
from app.assembler.kt_document_builder import assemble_kt_document
from app.agents.chat_agent import run_chat_turn
from app.memory.store import log_qa, add_to_session, get_session_history


# ============================== KT Generation Graph ==============================

class KTState(TypedDict, total=False):
    repo_id: str
    repo_root: str
    repo_name: str
    ingestion_result: dict
    symbol_graph: object
    gap_report: dict
    sections: dict
    diagram: str
    security_findings: dict
    kt_document: str


def kt_ingest_node(state: KTState) -> KTState:
    result = ingest_repository(state["repo_root"])
    g = build_symbol_graph(result["parsed_files"])
    index_chunks(state["repo_id"], result["chunks"])
    update_manifest(state["repo_id"], result["raw_files"])
    return {"ingestion_result": result, "symbol_graph": g}


def kt_gap_detect_node(state: KTState) -> KTState:
    gaps = detect_gaps(state["repo_root"], state["ingestion_result"]["parsed_files"])
    return {"gap_report": gaps}


def _structural_summary(parsed_files: dict) -> str:
    lines = []
    for path, pf in parsed_files.items():
        lines.append(f"File: {path}")
        if pf.imports:
            lines.append(f"  Imports: {', '.join(pf.imports[:15])}")
        for fn in pf.functions:
            route_tag = " [ROUTE]" if fn.is_route else ""
            lines.append(f"  Function: {fn.name}({', '.join(fn.args)}){route_tag}")
        for cls in getattr(pf, "classes", []):
            lines.append(f"  Class: {cls.name}(bases={cls.bases})")
            for m in cls.methods:
                lines.append(f"    Method: {m.name}({', '.join(m.args)})")
    return "\n".join(lines)


def kt_generate_sections_node(state: KTState) -> KTState:
    summary = _structural_summary(state["ingestion_result"]["parsed_files"])
    sections = {}

    if state["gap_report"].get("readme", {}).get("status") != "present":
        content, _ = generate_technical_section(summary)
        sections["technical"] = {"content": content}

    data_status = state["gap_report"].get("data_model_docs", {}).get("status")
    if data_status in ("missing", "partial"):
        content, _ = generate_data_section(summary)
        sections["data"] = {"content": content}

    content, _ = generate_business_section(summary)
    sections["business"] = {"content": content}

    return {"sections": sections}


def kt_verify_node(state: KTState) -> KTState:
    verified_sections = {}
    for name, section in state["sections"].items():
        claims = [line.strip() for line in section["content"].split(".") if len(line.strip()) > 20]
        evidence_chunks = state["ingestion_result"]["chunks"][:10]  # sampled evidence window
        verification = verify_section_claims(claims, evidence_chunks)
        verified_sections[name] = {**section, "verdicts": verification["verdicts"]}
    return {"sections": verified_sections}


def kt_security_node(state: KTState) -> KTState:
    findings = detect_security_patterns(
        state["ingestion_result"]["parsed_files"],
        state["ingestion_result"]["raw_files"],
        state["ingestion_result"]["redaction_report"],
    )
    return {"security_findings": findings}


def kt_diagram_node(state: KTState) -> KTState:
    diagram = build_dependency_diagram(state["symbol_graph"])
    return {"diagram": diagram}


def kt_assemble_node(state: KTState) -> KTState:
    doc = assemble_kt_document(
        repo_name=state["repo_name"],
        sections=state["sections"],
        diagram_mermaid=state["diagram"],
        security_findings=state["security_findings"],
        gap_report=state["gap_report"],
        coverage_report=state["ingestion_result"]["coverage_report"],
    )
    return {"kt_document": doc}


def build_kt_graph():
    graph = StateGraph(KTState)
    graph.add_node("ingest", kt_ingest_node)
    graph.add_node("gap_detect", kt_gap_detect_node)
    graph.add_node("generate_sections", kt_generate_sections_node)
    graph.add_node("verify", kt_verify_node)
    graph.add_node("security", kt_security_node)
    graph.add_node("build_diagram", kt_diagram_node)
    graph.add_node("assemble", kt_assemble_node)

    graph.set_entry_point("ingest")
    graph.add_edge("ingest", "gap_detect")
    graph.add_edge("gap_detect", "generate_sections")
    graph.add_edge("generate_sections", "verify")
    graph.add_edge("verify", "security")
    graph.add_edge("security", "build_diagram")
    graph.add_edge("build_diagram", "assemble")
    graph.add_edge("assemble", END)
    return graph.compile()


_kt_graph = None


def run_kt_generation(repo_id: str, repo_root: str, repo_name: str) -> dict:
    global _kt_graph
    if _kt_graph is None:
        _kt_graph = build_kt_graph()
    final_state = _kt_graph.invoke({"repo_id": repo_id, "repo_root": repo_root, "repo_name": repo_name})
    return final_state


# ============================== Chat Flow ==============================
# (kept as a direct function rather than a LangGraph state machine - the
#  classify -> route -> answer flow is a single linear decision with no
#  branching loops, so a plain function is clearer than a graph here;
#  the KT graph above has genuine multi-step branching that justifies
#  LangGraph's state machine.)

def run_chat(repo_id: str, session_id: str, question: str, symbol_graph, kt_document: str | None) -> dict:
    # Fetch history BEFORE adding the current question, so it reflects
    # prior turns only - the current question is passed separately.
    history = get_session_history(session_id)
    add_to_session(session_id, "user", question)

    result = run_chat_turn(repo_id, question, symbol_graph, kt_document, history)

    add_to_session(session_id, "assistant", result["answer"])
    log_qa(
        repo_id, question, result["answer"], result["category"],
        result.get("sources", [result.get("graph_node", "")]),
    )
    return result
