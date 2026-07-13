"""
Diagram builder (FR-7): generates a Mermaid module/dependency diagram
directly from the symbol graph's `imports` edges - not from an LLM's
guess about the architecture. This is what FR-7's "diagram must be
validated against the symbol graph as ground truth" is easy to satisfy:
the diagram IS the graph, rendered, so there's no drift between them by
construction.
"""


def build_dependency_diagram(graph) -> str:
    """Returns a Mermaid graph definition (module/file dependency view)."""
    lines = ["graph TD"]
    file_nodes = [n for n, d in graph.nodes(data=True) if d.get("type") == "file"]

    def safe_id(path: str) -> str:
        return path.replace("/", "_").replace(".", "_").replace("-", "_")

    for f in file_nodes:
        label = f.split("/")[-1]
        lines.append(f'    {safe_id(f)}["{label}"]')

    seen_edges = set()
    for u, v, data in graph.edges(data=True):
        if data.get("type") == "imports":
            edge_key = (u, v)
            if edge_key not in seen_edges:
                lines.append(f"    {safe_id(u)} --> {safe_id(v)}")
                seen_edges.add(edge_key)

    return "\n".join(lines)


def build_call_graph_diagram(graph, root_function_node: str, max_depth: int = 2) -> str:
    """Returns a Mermaid diagram of the call chain starting from a given
    function node - used for a specific 'how does X flow' visual."""
    lines = ["graph LR"]

    def safe_id(node: str) -> str:
        return node.replace("/", "_").replace(".", "_").replace("-", "_").replace(":", "_")

    visited = set()
    frontier = [(root_function_node, 0)]
    while frontier:
        node, depth = frontier.pop(0)
        if node in visited or depth > max_depth:
            continue
        visited.add(node)
        label = graph.nodes[node].get("name", node.split("::")[-1])
        lines.append(f'    {safe_id(node)}["{label}"]')
        for u, v, data in graph.out_edges(node, data=True):
            if data.get("type") == "calls":
                lines.append(f"    {safe_id(u)} --> {safe_id(v)}")
                frontier.append((v, depth + 1))

    return "\n".join(lines)


def diagram_matches_graph(diagram_text: str, graph) -> dict:
    """
    FR-7 test hook: validates that every node id referenced in a
    generated diagram actually corresponds to a real symbol-graph node.
    Since build_dependency_diagram() derives the diagram directly from
    the graph, this should always pass for diagrams produced by this
    module - this check exists to catch drift if a diagram is ever
    hand-edited or produced by a different path (e.g. an LLM-drafted
    diagram) without going through this builder.
    """
    graph_node_ids = {n.replace("/", "_").replace(".", "_").replace("-", "_") for n in graph.nodes}
    referenced_ids = set()
    for line in diagram_text.split("\n"):
        line = line.strip()
        if "[" in line and '"' in line:
            node_id = line.split("[")[0].strip()
            referenced_ids.add(node_id)

    unmatched = referenced_ids - graph_node_ids
    return {"consistent": len(unmatched) == 0, "unmatched_node_ids": list(unmatched)}
