"""
Structural Query Engine (UC-3a, FR-7a): answers "who calls X", "what
does X call", "where does data from X go" by traversing the symbol
graph - NOT by vector search. This is the mechanism that makes
structural answers precise and deterministic rather than a semantic
guess.

Every answer carries a `traced` vs `best-effort` confidence flag,
reflecting known symbol-graph coverage limits (decorators, dynamic
dispatch, DI containers, JS higher-order functions - see FR-7a).
"""
from app.config import settings
from app.ingestion.symbol_graph import search_symbols, find_callers, find_callees
from app.llm import chat


def _confidence_for_node(graph, node_id: str) -> str:
    """
    FR-7a: downgrade confidence to `best-effort` when the node's
    decorators or the file's parse method suggest the graph's coverage
    might be incomplete for this symbol.
    """
    data = graph.nodes[node_id]
    decorators = data.get("decorators", [])
    if any(any(pattern in d.lower() for pattern in settings.low_confidence_patterns) for d in decorators):
        return "best_effort"
    file_node = data.get("file")
    if file_node and file_node.endswith((".js", ".jsx", ".ts", ".tsx")):
        # v1 JS parsing is regex-based (Section 7.1 scoping decision) -
        # always best-effort, never traced
        return "best_effort"
    return "traced"


def answer_who_calls(graph, symbol_name: str) -> dict:
    matches = search_symbols(graph, symbol_name, node_type="function")
    if not matches:
        return {"found": False, "answer": f"No function matching '{symbol_name}' was found in the indexed symbol graph."}

    node_id = matches[0]["node"]
    callers = find_callers(graph, node_id)
    confidence = _confidence_for_node(graph, node_id)

    if not callers:
        narration = (
            f"No callers of `{matches[0]['name']}` (in {matches[0]['file']}) were found "
            f"within this repository's parsed code. It may be called externally, called "
            f"dynamically in a way the graph can't resolve, or unused."
        )
    else:
        caller_names = [c["node"].split("::")[-1] for c in callers]
        ambiguous_flag = any(c["ambiguous"] for c in callers)
        narration = f"`{matches[0]['name']}` is called by: {', '.join(caller_names)}."
        if ambiguous_flag:
            narration += (
                " Note: at least one of these matches was resolved by name only "
                "(not full scope resolution), so it may not be a true caller if "
                "multiple functions share that name in this repo."
            )

    return {"found": True, "answer": narration, "confidence": confidence, "node": node_id, "raw_callers": callers}


def answer_who_calls_this_or_data_flow(graph, symbol_name: str) -> dict:
    matches = search_symbols(graph, symbol_name, node_type="function")
    if not matches:
        return {"found": False, "answer": f"No function matching '{symbol_name}' was found in the indexed symbol graph."}

    node_id = matches[0]["node"]
    callees = find_callees(graph, node_id)
    confidence = _confidence_for_node(graph, node_id)

    if not callees:
        narration = f"`{matches[0]['name']}` doesn't call any other functions defined within this repository (it may call external/library functions not tracked in the graph)."
    else:
        callee_names = [c["node"].split("::")[-1] for c in callees]
        narration = f"`{matches[0]['name']}` calls: {', '.join(callee_names)} — this is the traced path data/control flows through after this function runs."

    return {"found": True, "answer": narration, "confidence": confidence, "node": node_id, "raw_callees": callees}


def narrate_structural_result(question: str, structural_result: dict) -> tuple[str, dict]:
    """
    The graph traversal itself is deterministic and needs no LLM. This
    optional narration step uses the LLM only to phrase the already-
    determined facts in natural language matching the user's specific
    question - it does not add, infer, or verify any new facts.
    """
    system = """Rephrase the following structural fact about a codebase \
into a natural, direct answer to the user's question. Do not add any \
information beyond what is given - only rephrase for clarity."""
    user = f"Question: {question}\n\nStructural fact: {structural_result['answer']}"
    return chat(system, user)
