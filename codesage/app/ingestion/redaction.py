"""
Secrets/PII redaction pass (FR-2a, NFR-7).

Runs on every file's content BEFORE it reaches chunking/indexing. Never
skips a file - it masks the specific matched span and returns the rest
of the file intact, so ingestion coverage stays complete (per the design
decision: "flag AND mask, not skip").

Two independent detection strategies, combined:
1. Regex patterns for known secret formats (AWS keys, GitHub tokens,
   Slack tokens, generic API key assignments, private key blocks, email
   addresses, JWTs).
2. Shannon entropy scoring for high-randomness strings that don't match
   a known pattern but are still very likely to be secrets (e.g. a
   hardcoded password).

This module is intentionally dependency-light (stdlib `re` + `math`)
so it has zero setup cost and can't itself become a source of failures
in the one place where failing open would be a real problem.
"""
import math
import re
from dataclasses import dataclass

from app.config import settings

# --- Regex-based detectors: (name, pattern, kind label used in the marker) ---
_REGEX_PATTERNS = [
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}"), "AWS_KEY"),
    ("aws_secret_key", re.compile(r"(?i)aws_secret_access_key\s*=\s*['\"]?[A-Za-z0-9/+=]{40}['\"]?"), "AWS_SECRET"),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,255}"), "GITHUB_TOKEN"),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,72}"), "SLACK_TOKEN"),
    ("generic_api_key_assignment", re.compile(
        r"(?i)(api[_-]?key|secret[_-]?key|access[_-]?token|password)\s*[:=]\s*['\"][A-Za-z0-9_\-/+=]{12,}['\"]"
    ), "CREDENTIAL"),
    ("private_key_block", re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]+?-----END (RSA |EC |OPENSSH )?PRIVATE KEY-----"), "PRIVATE_KEY"),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), "JWT"),
    ("email", re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"), "EMAIL"),
    ("connection_string", re.compile(
        r"(?i)(postgres|mysql|mongodb)(\+\w+)?://[^:\s]+:[^@\s]+@[^\s/]+"
    ), "CONNECTION_STRING"),
]


def _shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    freq = {}
    for ch in s:
        freq[ch] = freq.get(ch, 0) + 1
    n = len(s)
    return -sum((count / n) * math.log2(count / n) for count in freq.values())


# Tokens that look like quoted string literals worth entropy-checking.
# Matches quoted content with NO internal whitespace, at least
# entropy_min_token_len chars. The no-whitespace constraint is doing two
# jobs at once: (1) real secrets/tokens essentially never contain spaces,
# so this is a strong, cheap filter against false-positiving on natural
# language docstrings/comments/prose, and (2) it prevents the regex from
# ever spanning across a newline (let alone a whole multi-line
# triple-quoted docstring), since any whitespace - including newlines -
# terminates the match.
_CANDIDATE_TOKEN_RE = re.compile(r"""['"]([^'"\s]{%d,})['"]""" % settings.entropy_min_token_len)


@dataclass
class RedactionMatch:
    kind: str
    method: str  # "regex" or "entropy"
    start: int
    end: int
    original_len: int


def _apply_regex_redaction(text: str) -> list[RedactionMatch]:
    matches = []
    for name, pattern, kind in _REGEX_PATTERNS:
        for m in pattern.finditer(text):
            matches.append(RedactionMatch(
                kind=kind, method="regex", start=m.start(), end=m.end(),
                original_len=m.end() - m.start(),
            ))
    return matches


def _apply_entropy_redaction(text: str, already_matched_spans: list[tuple[int, int]]) -> list[RedactionMatch]:
    matches = []
    for m in _CANDIDATE_TOKEN_RE.finditer(text):
        token = m.group(1)
        if any(m.start() < end and m.end() > start for start, end in already_matched_spans):
            continue
        entropy = _shannon_entropy(token)
        if entropy >= settings.entropy_threshold:
            matches.append(RedactionMatch(
                kind="HIGH_ENTROPY_STRING", method="entropy",
                start=m.start(1), end=m.end(1), original_len=len(token),
            ))
    return matches


def _resolve_overlaps(matches: list[RedactionMatch]) -> list[RedactionMatch]:
    """
    Regex patterns can legitimately overlap (e.g. an email-shaped
    substring inside a connection string). Applying overlapping
    redactions naively corrupts the surrounding text, so this keeps only
    non-overlapping matches: sorted by start position, preferring the
    LONGEST match when two candidates start at (or near) the same place.
    """
    if not matches:
        return []
    ordered = sorted(matches, key=lambda m: (m.start, -(m.end - m.start)))
    resolved = [ordered[0]]
    for m in ordered[1:]:
        last = resolved[-1]
        if m.start >= last.end:
            resolved.append(m)
        elif (m.end - m.start) > (last.end - last.start):
            # a later-starting match is actually longer/more specific -
            # e.g. CONNECTION_STRING fully containing an EMAIL match -
            # prefer it
            resolved[-1] = m
    return resolved


def redact(text: str) -> dict:
    """
    Returns:
        {
            "redacted_text": str,       # safe to index/cite/publish
            "matches": [...],
            "match_count": int,
        }
    """
    regex_matches = _apply_regex_redaction(text)
    regex_spans = [(m.start, m.end) for m in regex_matches]
    entropy_matches = _apply_entropy_redaction(text, regex_spans)

    all_matches = _resolve_overlaps(regex_matches + entropy_matches)
    all_matches.sort(key=lambda m: m.start, reverse=True)  # apply back-to-front

    redacted = text
    for m in all_matches:
        marker = settings.redaction_marker_format.format(kind=m.kind)
        redacted = redacted[: m.start] + marker + redacted[m.end :]

    return {
        "redacted_text": redacted,
        "matches": [
            {"kind": m.kind, "method": m.method, "original_length": m.original_len}
            for m in all_matches
        ],
        "match_count": len(all_matches),
    }
