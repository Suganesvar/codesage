"""
Publish Agent (FR-15, NFR-2): "model proposes, system disposes" pattern
reused from the earlier Sentinel project. Publishing to Confluence is a
real write action, so this module NEVER calls publish_to_confluence
directly from a request - it only returns a proposal. A separate,
explicit approval call is required to actually execute it.
"""
import asyncio

from app.publish.mcp_clients import publish_to_confluence
from app.assembler.kt_document_builder import assemble_page_tree


def propose_publish(repo_name: str, kt_markdown: str, space_key: str, parent_page_id: str) -> dict:
    """Returns a proposal, does NOT publish."""
    pages = assemble_page_tree(kt_markdown)
    return {
        "status": "pending_approval",
        "risk": "medium",
        "action": "publish_to_confluence",
        "space_key": space_key,
        "parent_page_id": parent_page_id,
        "page_count": len(pages),
        "page_titles": [p["title"] for p in pages],
        "pages": pages,
    }


def approve_and_publish(space_key: str, parent_page_id: str, pages: list[dict]) -> dict:
    """Only called after explicit human approval via the API."""
    result = asyncio.run(publish_to_confluence(space_key, parent_page_id, pages))
    return {"status": "published", "result": result}
