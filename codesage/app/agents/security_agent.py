"""
Security Lens Agent (FR-5a): deterministic PATTERN DETECTION only.
Explicitly NOT a security audit - this reuses the redaction pass's
detection logic plus a small set of additional regex/AST checks
(string-concatenated SQL, missing input validation hints on route
handlers). The output always states this scope limitation.

This is the one cherry-picked idea from the broader "Security Lens" gap
review item, deliberately kept narrow per the v1.2 plan revision.
"""
import re

from app.ingestion.parse_python import ParsedFile

_SQL_CONCAT_RE = re.compile(
    r"""(?i)(execute|query)\s*\(\s*['"].*?['"]\s*\+|f['"].*?(select|insert|update|delete)\s.*?\{"""
)

SCOPE_STATEMENT = (
    "Scope note: this section reflects automated PATTERN DETECTION only "
    "(hardcoded credentials caught during redaction, string-concatenated "
    "SQL, missing input validation hints). It is NOT a security audit and "
    "should not be treated as a substitute for a proper security review."
)


def detect_security_patterns(parsed_files: dict[str, ParsedFile], raw_files: dict[str, str], redaction_report: dict[str, int]) -> dict:
    findings = []

    # 1. Redaction hits are themselves security findings worth surfacing
    # (they were masked before indexing, but the FACT that a file
    # contained a hardcoded credential is still worth flagging)
    for path, count in redaction_report.items():
        if count > 0:
            findings.append({
                "type": "hardcoded_credential",
                "file": path,
                "detail": f"{count} credential-shaped string(s) detected and redacted before indexing.",
            })

    # 2. String-concatenated SQL (naive but useful pattern check)
    for path, content in raw_files.items():
        if _SQL_CONCAT_RE.search(content):
            findings.append({
                "type": "possible_sql_injection_pattern",
                "file": path,
                "detail": "Found a query construction pattern that concatenates or f-string-interpolates values directly into SQL text, rather than using parameterized queries.",
            })

    # 3. Route handlers with no apparent validation call in their body
    # (best-effort heuristic: no call to anything named like a validator)
    for path, pf in parsed_files.items():
        for fn in getattr(pf, "functions", []):
            if fn.is_route:
                has_validation_hint = any(
                    "valid" in c.lower() or "schema" in c.lower() or "pydantic" in c.lower()
                    for c in fn.calls
                )
                if not has_validation_hint and fn.args:
                    findings.append({
                        "type": "route_missing_validation_hint",
                        "file": path,
                        "function": fn.name,
                        "detail": f"Route handler '{fn.name}' takes arguments but no validation-related call was detected in its body. May already validate elsewhere (e.g. framework-level) - flagged as a hint, not a confirmed gap.",
                    })

    return {"scope_statement": SCOPE_STATEMENT, "findings": findings}
