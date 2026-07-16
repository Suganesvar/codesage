"""
JS/TS source parser (FR-2), scoped per the locked v1 decision in Section
7.1 of the project plan: functions, classes, imports/exports, and
Express/Next-style route decorators only. No full AST - this is a
regex-based best-effort extractor, NOT a real parser.

This means it WILL miss things a true parser (tree-sitter) would catch:
arrow functions assigned to object properties, decorators, generics,
JSX prop-tracing. That's an explicit, documented v1 limitation (FR-7a
downstream marks any chat answer relying on this data as `best-effort`,
never `traced`, to be honest about that gap) - not a silent gap.
"""
import re

from app.ingestion.parse_python import ParsedFunction, ParsedFile

_IMPORT_RE = re.compile(r"""import\s+(?:.+?\s+from\s+)?['"]([^'"]+)['"]""")
_REQUIRE_RE = re.compile(r"""require\(\s*['"]([^'"]+)['"]\s*\)""")

_FUNCTION_DECL_RE = re.compile(
    r"(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(([^)]*)\)"
)
_ARROW_FUNCTION_RE = re.compile(
    r"(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s+)?\(([^)]*)\)\s*=>"
)
_CLASS_RE = re.compile(r"(?:export\s+)?class\s+(\w+)(?:\s+extends\s+(\w+))?")

# Express-style: app.get('/path', handler) / router.post(...)
_ROUTE_RE = re.compile(
    r"(?:app|router)\.(get|post|put|delete|patch)\s*\(\s*['\"]([^'\"]+)['\"]"
)

_CALL_RE = re.compile(r"(\w+)\s*\(")
_JS_KEYWORDS = {"if", "for", "while", "switch", "function", "catch"}


def _extract_calls(body: str) -> list[str]:
    return list({m.group(1) for m in _CALL_RE.finditer(body) if m.group(1) not in _JS_KEYWORDS})


def _matching_brace_end(source: str, open_brace_pos: int) -> int:
    """
    Naive brace-depth counter (no string/comment awareness - a documented
    limitation of the v1 regex-based approach) starting from a `{` found
    at open_brace_pos. Returns the index just past the matching `}`, or
    the end of the file if no match is found (malformed/truncated input).
    """
    depth = 0
    i = open_brace_pos
    n = len(source)
    while i < n:
        c = source[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def _function_body_end(source: str, signature_end: int) -> int:
    """
    Finds the end position of a function's body starting just after its
    signature match. If a `{` follows (normal function / block-bodied
    arrow), matches braces to find the real closing `}`. Otherwise (an
    expression-bodied arrow like `(x) => x + 1`), ends at the next
    statement boundary (`;` or newline).
    """
    j = signature_end
    n = len(source)
    while j < n and source[j] in " \t\n\r":
        j += 1
    if j < n and source[j] == "{":
        return _matching_brace_end(source, j)
    semi = source.find(";", signature_end)
    newline = source.find("\n", signature_end)
    candidates = [x for x in (semi, newline) if x != -1]
    return (min(candidates) + 1) if candidates else n


def _slice_to_next_boundary(source: str, start: int) -> str:
    """
    Best-effort body boundary: cut at whichever comes first - the next
    top-level function/arrow/class declaration, or 2000 chars as a hard
    cap. This is still approximate (no real brace-matching), but avoids
    the worse failure mode of bleeding calls from the *next* function
    into this one's call list.
    """
    window = source[start: start + 2000]
    next_boundaries = [
        m.start() for pattern in (_FUNCTION_DECL_RE, _ARROW_FUNCTION_RE, _CLASS_RE)
        for m in pattern.finditer(window)
    ]
    # Known limitation (documented, not silent): without real brace
    # matching, a function with no following function/arrow/class
    # declaration in its file (e.g. the last function before top-level
    # statements like route registrations or module.exports) will still
    # have those trailing statements bleed into its `calls` list. This is
    # the specific, expected cost of the v1 regex-based approach and is
    # exactly why FR-7a downstream tags all JS structural answers
    # `best-effort`, never `traced`.
    cut = min(next_boundaries) if next_boundaries else len(window)
    return window[:cut]


def parse_js_file(path: str, source: str) -> ParsedFile:
    """
    Best-effort extraction. Never raises - regex has no concept of a
    'syntax error' the way ast.parse does, so this always returns
    *something*, even if it's sparse for an unusual file. That sparsity
    is exactly what FR-7a's `best-effort` confidence flag exists to be
    honest about downstream.
    """
    imports = [m.group(1) for m in _IMPORT_RE.finditer(source)]
    imports += [m.group(1) for m in _REQUIRE_RE.finditer(source)]

    routes = [(m.group(1).upper(), m.group(2)) for m in _ROUTE_RE.finditer(source)]

    functions = []
    for m in _FUNCTION_DECL_RE.finditer(source):
        name, args_str = m.group(1), m.group(2)
        args = [a.strip().split("=")[0].strip() for a in args_str.split(",") if a.strip()]
        body_end = _function_body_end(source, m.end())
        # calls extraction deliberately uses the shorter next-boundary
        # window (see _slice_to_next_boundary docstring) to avoid
        # over-counting calls made by nested closures; end_lineno for
        # chunking purposes uses the real brace-matched body end so the
        # indexed chunk contains the function's actual body.
        calls_body = _slice_to_next_boundary(source, m.end())
        functions.append(ParsedFunction(
            name=name, args=args, docstring=None, decorators=[],
            lineno=source[: m.start()].count("\n") + 1,
            end_lineno=source[: body_end].count("\n") + 1,
            is_route=False,
            calls=_extract_calls(calls_body),
        ))

    for m in _ARROW_FUNCTION_RE.finditer(source):
        name, args_str = m.group(1), m.group(2)
        args = [a.strip().split("=")[0].strip() for a in args_str.split(",") if a.strip()]
        body_end = _function_body_end(source, m.end())
        calls_body = _slice_to_next_boundary(source, m.end())
        functions.append(ParsedFunction(
            name=name, args=args, docstring=None, decorators=[],
            lineno=source[: m.start()].count("\n") + 1,
            end_lineno=source[: body_end].count("\n") + 1,
            is_route=False,
            calls=_extract_calls(calls_body),
        ))

    # Best-effort route association: does the route path textually relate
    # to the function name? This is intentionally approximate (regex has
    # no scope/reference resolution) - always downstream-tagged
    # `best-effort`, never `traced`.
    route_paths = [r[1] for r in routes]
    for fn in functions:
        for path_str in route_paths:
            normalized = path_str.strip("/").replace("-", "_").replace("/", "_")
            if fn.name.lower() in normalized or normalized in fn.name.lower():
                fn.is_route = True
                break

    return ParsedFile(
        path=path,
        imports=sorted(set(imports)),
        functions=functions,
        classes=[],  # v1 scope: class extraction deferred, see Section 7.1
        module_docstring=None,
        parse_error=None if (functions or imports) else "no_recognizable_constructs_found",
    )
