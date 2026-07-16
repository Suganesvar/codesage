"""
Symbol graph (FR-2): a networkx MultiDiGraph over the parsed repository
with TYPED edges - `imports`, `calls`, `defines` - instead of unlabeled
connections. This is what elevates the system from "vector search over
code text" to genuine structural reasoning: "what would break if X
changes" is a graph traversal, not a similarity search.

Node types: `file`, `function`, `class`
Edge types: `imports` (file -> file), `defines` (file -> function/class,
class -> method), `calls` (function -> function, best-effort by name
matching within the repo's known symbols)
"""
import networkx as nx

from app.ingestion.parse_python import ParsedFile


def build_symbol_graph(parsed_files: dict[str, ParsedFile]) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()

    # pass 1: create all nodes so `calls` edges (pass 2) can resolve targets
    function_index: dict[str, list[str]] = {}  # function name -> list of node ids that define it

    for path, pf in parsed_files.items():
        g.add_node(path, type="file", parse_error=pf.parse_error)

        for fn in pf.functions:
            node_id = f"{path}::{fn.name}"
            g.add_node(node_id, type="function", name=fn.name, file=path,
                       lineno=fn.lineno, is_route=fn.is_route, docstring=fn.docstring,
                       decorators=fn.decorators)
            g.add_edge(path, node_id, type="defines")
            function_index.setdefault(fn.name, []).append(node_id)

        for cls in pf.classes:
            class_node_id = f"{path}::{cls.name}"
            g.add_node(class_node_id, type="class", name=cls.name, file=path,
                       lineno=cls.lineno, bases=cls.bases, docstring=cls.docstring)
            g.add_edge(path, class_node_id, type="defines")
            for m in cls.methods:
                method_node_id = f"{path}::{cls.name}.{m.name}"
                g.add_node(method_node_id, type="function", name=m.name, file=path,
                           lineno=m.lineno, is_route=m.is_route, docstring=m.docstring,
                           decorators=m.decorators, class_name=cls.name)
                g.add_edge(class_node_id, method_node_id, type="defines")
                function_index.setdefault(m.name, []).append(method_node_id)

    # pass 2: resolve `calls` edges by name (best-effort - a name-based
    # match, not true scope resolution; a function calling a same-named
    # function in a different module can produce a false edge here, which
    # is exactly why structural answers relying on ambiguous name
    # resolution should be flagged - see FR-7a)
    for path, pf in parsed_files.items():
        all_functions = list(pf.functions)
        for cls in pf.classes:
            all_functions.extend(cls.methods)

        for fn in all_functions:
            caller_id = f"{path}::{fn.name}" if fn not in [m for c in pf.classes for m in c.methods] else None
            if caller_id is None:
                # it's a method - find its qualified id
                for cls in pf.classes:
                    if fn in cls.methods:
                        caller_id = f"{path}::{cls.name}.{fn.name}"
                        break
            if caller_id is None or caller_id not in g:
                continue

            for called_name in fn.calls:
                targets = function_index.get(called_name, [])
                ambiguous = len(targets) > 1
                for target_id in targets:
                    g.add_edge(caller_id, target_id, type="calls", ambiguous=ambiguous)

    # pass 3: imports as file->file edges where resolvable to a known file
    # in the repo (best-effort match on module name fragments)
    path_by_module_guess = {}
    for path in parsed_files:
        stem = path.replace("/", ".").rsplit(".", 1)[0]
        path_by_module_guess[stem] = path

    for path, pf in parsed_files.items():
        for imp in pf.imports:
            for stem, target_path in path_by_module_guess.items():
                if stem.endswith(imp) or imp.endswith(stem.split(".")[-1]):
                    if target_path != path:
                        g.add_edge(path, target_path, type="imports")
                    break

    return g


def find_callers(g: nx.MultiDiGraph, function_node_id: str) -> list[dict]:
    """Who calls this function? Used by UC-3a structural queries."""
    callers = []
    for u, v, data in g.in_edges(function_node_id, data=True):
        if data.get("type") == "calls":
            callers.append({"node": u, "ambiguous": data.get("ambiguous", False)})
    return callers


def find_callees(g: nx.MultiDiGraph, function_node_id: str) -> list[dict]:
    """What does this function call? Used by UC-3a structural queries."""
    callees = []
    for u, v, data in g.out_edges(function_node_id, data=True):
        if data.get("type") == "calls":
            callees.append({"node": v, "ambiguous": data.get("ambiguous", False)})
    return callees


def find_dependents(g: nx.MultiDiGraph, file_path: str, max_hops: int = 2) -> set[str]:
    """
    Which files (transitively, up to max_hops) import this file? This is
    the core of change-impact mapping (FR-11, NFR-10): "if this file
    changes, what else might be affected."
    """
    dependents = set()
    frontier = {file_path}
    for _ in range(max_hops):
        next_frontier = set()
        for node in frontier:
            for u, v, data in g.in_edges(node, data=True):
                if data.get("type") == "imports" and u not in dependents:
                    dependents.add(u)
                    next_frontier.add(u)
        if not next_frontier:
            break
        frontier = next_frontier
    return dependents


def search_symbols(g: nx.MultiDiGraph, query: str, node_type: str | None = None) -> list[dict]:
    """Simple substring search over node names - used for the Repository
    Search capability and to resolve a natural-language function name
    reference (e.g. "process_payment") to a graph node id."""
    results = []
    for node_id, data in g.nodes(data=True):
        if node_type and data.get("type") != node_type:
            continue
        name = data.get("name", node_id)
        if query.lower() in name.lower():
            results.append({"node": node_id, **data})
    return results
