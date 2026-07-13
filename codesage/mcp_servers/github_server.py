"""
GitHub MCP server: exposes read-only repository access as MCP tools.

v1 implementation clones via `git clone` under the hood (subprocess) -
this is functionally equivalent read access to what a hosted GitHub MCP
server provides, wrapped in the same tool-call interface, so swapping in
a real hosted GitHub MCP server later is a client-side change only
(app/tools would point at a different server), not an agent-logic
change.
"""
import os
import subprocess
import uuid

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("codesage-github-server")

CLONE_ROOT = os.getenv("CODESAGE_CLONE_DIR", "./data/repos")


@mcp.tool()
def clone_repo(repo_url: str) -> dict:
    """
    Clones a public GitHub repository (shallow, read-only) into a local
    working directory and returns the local path plus a repo_id.
    """
    os.makedirs(CLONE_ROOT, exist_ok=True)
    repo_id = str(uuid.uuid4())[:8]
    target_dir = os.path.join(CLONE_ROOT, repo_id)

    try:
        subprocess.run(
            ["git", "clone", "--depth", "1", repo_url, target_dir],
            check=True, capture_output=True, timeout=120,
        )
    except subprocess.CalledProcessError as e:
        return {"success": False, "error": e.stderr.decode(errors="ignore")}
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "clone timed out after 120s"}

    return {"success": True, "repo_id": repo_id, "local_path": target_dir}


@mcp.tool()
def list_files(local_path: str) -> dict:
    """Lists all files in a cloned repository (respecting .git exclusion)."""
    files = []
    for root, dirs, filenames in os.walk(local_path):
        dirs[:] = [d for d in dirs if d != ".git"]
        for f in filenames:
            files.append(os.path.relpath(os.path.join(root, f), local_path))
    return {"files": files, "count": len(files)}


@mcp.tool()
def read_file(local_path: str, relative_file_path: str) -> dict:
    """Reads a single file's raw content from a cloned repository."""
    full_path = os.path.join(local_path, relative_file_path)
    try:
        with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        return {"success": True, "content": content}
    except Exception as e:
        return {"success": False, "error": str(e)}


if __name__ == "__main__":
    mcp.run(transport="stdio")
