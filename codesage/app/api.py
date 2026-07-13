"""
FastAPI service exposing CodeSage.

Run: uvicorn app.api:app --reload --port 8000
"""
import asyncio
import uuid

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.graph import run_kt_generation, run_chat
from app.publish.mcp_clients import clone_repo
from app.publish.publish_agent import propose_publish, approve_and_publish
from app.agents.change_detector import run_change_detection_cycle
from app.ingestion.pipeline import ingest_repository
from app.ingestion.symbol_graph import build_symbol_graph
from app.memory.store import get_qa_history

app = FastAPI(
    title="CodeSage",
    description="Agentic repository KT generator and codebase chat assistant.",
    version="0.1.0",
)

# in-memory registry of ingested repos for this process (repo_id -> {repo_root, symbol_graph, kt_document})
_repo_registry: dict[str, dict] = {}


class IngestRequest(BaseModel):
    repo_url: str


class KTGenerateRequest(BaseModel):
    repo_id: str


class ChatRequest(BaseModel):
    repo_id: str
    session_id: str
    question: str


class RefreshRequest(BaseModel):
    repo_id: str


class PublishProposalRequest(BaseModel):
    repo_id: str
    space_key: str
    parent_page_id: str


class PublishApprovalRequest(BaseModel):
    space_key: str
    parent_page_id: str
    pages: list[dict]


@app.post("/v1/ingest")
def ingest(req: IngestRequest):
    clone_result = asyncio.run(clone_repo(req.repo_url))
    if not clone_result.get("success"):
        raise HTTPException(400, f"Clone failed: {clone_result.get('error')}")

    repo_id = clone_result["repo_id"]
    repo_root = clone_result["local_path"]

    result = ingest_repository(repo_root)
    g = build_symbol_graph(result["parsed_files"])

    _repo_registry[repo_id] = {
        "repo_root": repo_root,
        "repo_name": req.repo_url.rstrip("/").split("/")[-1],
        "symbol_graph": g,
        "kt_document": None,
        "coverage_report": result["coverage_report"],
        "redaction_report": result["redaction_report"],
    }

    return {
        "repo_id": repo_id,
        "file_count": len(result["parsed_files"]),
        "chunk_count": len(result["chunks"]),
        "coverage_report": result["coverage_report"],
        "redaction_summary": {"files_with_secrets_found": sum(1 for v in result["redaction_report"].values() if v > 0)},
    }


@app.post("/v1/generate-kt")
def generate_kt(req: KTGenerateRequest):
    entry = _repo_registry.get(req.repo_id)
    if not entry:
        raise HTTPException(404, "repo_id not found - ingest it first via /v1/ingest")

    final_state = run_kt_generation(req.repo_id, entry["repo_root"], entry["repo_name"])
    entry["kt_document"] = final_state["kt_document"]
    entry["symbol_graph"] = final_state["symbol_graph"]

    return {
        "repo_id": req.repo_id,
        "kt_document": final_state["kt_document"],
        "gap_report": final_state["gap_report"],
        "security_findings": final_state["security_findings"],
    }


@app.post("/v1/chat")
def chat(req: ChatRequest):
    entry = _repo_registry.get(req.repo_id)
    if not entry:
        raise HTTPException(404, "repo_id not found - ingest it first via /v1/ingest")

    result = run_chat(req.repo_id, req.session_id, req.question, entry["symbol_graph"], entry["kt_document"])
    return result


@app.post("/v1/refresh")
def refresh(req: RefreshRequest):
    entry = _repo_registry.get(req.repo_id)
    if not entry:
        raise HTTPException(404, "repo_id not found - ingest it first via /v1/ingest")

    current = ingest_repository(entry["repo_root"])
    g = build_symbol_graph(current["parsed_files"])
    cycle_result = run_change_detection_cycle(req.repo_id, current["raw_files"], g)
    entry["symbol_graph"] = g
    return cycle_result


@app.get("/v1/history/{repo_id}")
def history(repo_id: str, limit: int = 50):
    return get_qa_history(repo_id, limit=limit)


@app.post("/v1/publish/propose")
def publish_propose(req: PublishProposalRequest):
    entry = _repo_registry.get(req.repo_id)
    if not entry or not entry.get("kt_document"):
        raise HTTPException(400, "No KT document generated yet for this repo - call /v1/generate-kt first")
    return propose_publish(entry["repo_name"], entry["kt_document"], req.space_key, req.parent_page_id)


@app.post("/v1/publish/approve")
def publish_approve(req: PublishApprovalRequest):
    """
    Executes the Confluence publish AFTER explicit human approval - the
    other half of the propose -> approve -> execute pattern (FR-15, NFR-2).
    """
    return approve_and_publish(req.space_key, req.parent_page_id, req.pages)


@app.get("/health")
def health():
    return {"status": "ok"}
