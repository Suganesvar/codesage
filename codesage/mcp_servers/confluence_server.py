"""
Confluence MCP server: exposes publish/update tools for a page-tree.

v1 uses an in-memory/file-backed mock "Confluence space" so the project
is runnable without a real Confluence Cloud account. This is the
documented swap point for a real Confluence Cloud REST API-backed MCP
server (same tool interface: publish_page_tree(pages, parent_page_id) -
only the implementation of this file would change).

Per the locked v1 scoping decision (Section 7.1): supports create/update
of a single page-tree under a specified parent page, converting Markdown
to a Confluence-Storage-Format-like structure. Mermaid diagrams are
represented as fenced code blocks here (a real integration would render
to PNG via mermaid-cli and attach as an image, per the plan - noted as
the exact swap point below).
"""
import json
import uuid
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("codesage-confluence-server")

_STORE_FILE = "mcp_servers/confluence_mock_store.json"


def _load_store() -> dict:
    try:
        with open(_STORE_FILE, "r") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"spaces": {}}


def _save_store(store: dict) -> None:
    with open(_STORE_FILE, "w") as f:
        json.dump(store, f, indent=2)


@mcp.tool()
def publish_page_tree(space_key: str, parent_page_id: str, pages: list[dict]) -> dict:
    """
    Publishes a page tree under a parent page. `pages` is a list of
    {"title": str, "content": str} dicts (Markdown content - in a real
    Confluence integration this would be converted to Storage Format
    XHTML here, and any mermaid code fences rendered to PNG via
    mermaid-cli and attached as images, per the plan's locked scoping
    decision).

    THIS TOOL HAS A REAL SIDE EFFECT and must only be called after
    explicit human approval - enforced by the caller (app/tools layer),
    not by this server itself.
    """
    store = _load_store()
    space = store["spaces"].setdefault(space_key, {"pages": {}})

    published_ids = []
    for page in pages:
        page_id = str(uuid.uuid4())[:8]
        space["pages"][page_id] = {
            "title": page["title"],
            "content": page["content"],
            "parent_page_id": parent_page_id,
            "published_at": datetime.now(timezone.utc).isoformat(),
        }
        published_ids.append(page_id)

    _save_store(store)
    return {"success": True, "space_key": space_key, "published_page_ids": published_ids}


@mcp.tool()
def list_published_pages(space_key: str) -> dict:
    """Lists all pages published to a (mock) Confluence space."""
    store = _load_store()
    return {"pages": store["spaces"].get(space_key, {}).get("pages", {})}


if __name__ == "__main__":
    mcp.run(transport="stdio")
