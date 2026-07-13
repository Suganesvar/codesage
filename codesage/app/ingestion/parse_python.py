"""
Python source parser (FR-2). Uses the stdlib `ast` module for precise,
deterministic extraction - no LLM involved in parsing itself, only in
later stages that reason over what was parsed.

Extracts, per file:
- imports (module-level)
- function definitions (name, args, docstring, decorators, line range)
- class definitions (name, bases, methods, docstring, line range)
- route-like decorators (@app.get, @app.post, etc.) flagged for the
  Technical lens's API surface detection
"""
import ast
from dataclasses import dataclass, field


ROUTE_DECORATOR_HINTS = ("get", "post", "put", "delete", "patch", "route", "websocket")


@dataclass
class ParsedFunction:
    name: str
    args: list[str]
    docstring: str | None
    decorators: list[str]
    lineno: int
    end_lineno: int
    is_route: bool
    calls: list[str] = field(default_factory=list)  # names of functions this one calls


@dataclass
class ParsedClass:
    name: str
    bases: list[str]
    docstring: str | None
    methods: list[ParsedFunction]
    lineno: int
    end_lineno: int


@dataclass
class ParsedFile:
    path: str
    imports: list[str]
    functions: list[ParsedFunction]
    classes: list[ParsedClass]
    module_docstring: str | None
    parse_error: str | None = None


def _decorator_name(node) -> str:
    if isinstance(node, ast.Call):
        return _decorator_name(node.func)
    if isinstance(node, ast.Attribute):
        return f"{_decorator_name(node.value)}.{node.attr}"
    if isinstance(node, ast.Name):
        return node.id
    return "unknown_decorator"


def _is_route_decorator(decorator_names: list[str]) -> bool:
    return any(
        any(hint in d.lower() for hint in ROUTE_DECORATOR_HINTS)
        for d in decorator_names
    )


def _extract_calls(node) -> list[str]:
    """Collects names of functions/methods called within a function body -
    the raw material for the symbol graph's `calls` edges (FR-2)."""
    calls = []
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name):
                calls.append(func.id)
            elif isinstance(func, ast.Attribute):
                calls.append(func.attr)
    return calls


def _parse_function(node) -> ParsedFunction:
    decorators = [_decorator_name(d) for d in node.decorator_list]
    args = [a.arg for a in node.args.args]
    docstring = ast.get_docstring(node)
    return ParsedFunction(
        name=node.name,
        args=args,
        docstring=docstring,
        decorators=decorators,
        lineno=node.lineno,
        end_lineno=getattr(node, "end_lineno", node.lineno),
        is_route=_is_route_decorator(decorators),
        calls=_extract_calls(node),
    )


def _parse_class(node) -> ParsedClass:
    bases = []
    for b in node.bases:
        if isinstance(b, ast.Name):
            bases.append(b.id)
        elif isinstance(b, ast.Attribute):
            bases.append(b.attr)
    methods = [
        _parse_function(n) for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    return ParsedClass(
        name=node.name,
        bases=bases,
        docstring=ast.get_docstring(node),
        methods=methods,
        lineno=node.lineno,
        end_lineno=getattr(node, "end_lineno", node.lineno),
    )


def parse_python_file(path: str, source: str) -> ParsedFile:
    """
    Parses already-redacted source text. Never raises - a syntax error
    or unsupported construct results in a ParsedFile with parse_error set
    and empty extraction lists, so ingestion can fall back to naive
    chunking for this file (NFR-3) instead of failing the whole run.
    """
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as e:
        return ParsedFile(path=path, imports=[], functions=[], classes=[],
                           module_docstring=None, parse_error=str(e))

    imports = []
    functions = []
    classes = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            imports.extend(f"{module}.{alias.name}" if module else alias.name for alias in node.names)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(_parse_function(node))
        elif isinstance(node, ast.ClassDef):
            classes.append(_parse_class(node))

    return ParsedFile(
        path=path,
        imports=sorted(set(imports)),
        functions=functions,
        classes=classes,
        module_docstring=ast.get_docstring(tree),
    )
