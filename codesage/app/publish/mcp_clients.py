"""
MCP client wrappers: connect to the GitHub and Confluence MCP servers
over stdio. Kept separate from the servers themselves so swapping either
server implementation later never requires touching agent code.
"""
import json
import sys
from contextlib import asynccontextmanager

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

GITHUB_SERVER_PARAMS = StdioServerParameters(command=sys.executable, args=["mcp_servers/github_server.py"])
CONFLUENCE_SERVER_PARAMS = StdioServerParameters(command=sys.executable, args=["mcp_servers/confluence_server.py"])


@asynccontextmanager
async def _session(params):
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


async def clone_repo(repo_url: str) -> dict:
    async with _session(GITHUB_SERVER_PARAMS) as session:
        result = await session.call_tool("clone_repo", arguments={"repo_url": repo_url})
        if not result.content:
            return {"success": False, "error": "empty response from github MCP server"}
        return json.loads(result.content[0].text)


async def publish_to_confluence(space_key: str, parent_page_id: str, pages: list[dict]) -> dict:
    """
    Risk: medium/high (real write action). Must only be called after
    explicit human approval - see app/agents/publish_agent.py, which is
    the only caller permitted to invoke this.
    """
    async with _session(CONFLUENCE_SERVER_PARAMS) as session:
        result = await session.call_tool(
            "publish_page_tree",
            arguments={"space_key": space_key, "parent_page_id": parent_page_id, "pages": pages},
        )
        if not result.content:
            return {"success": False, "error": "empty response from confluence MCP server"}
        return json.loads(result.content[0].text)
