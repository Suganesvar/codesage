# CodeSage — End-to-End Build Plan

This documents how CodeSage was actually built, in the order it was
built, including what was tested and how. Use this alongside
`CodeSage_Project_Plan.md` (the earlier R&D planning document) — that
document is the *why*, this one is the *how* and *what got verified*.

---

## Build Order (and why this order)

Every later stage depends on ingestion being correct, so the build
proceeded strictly bottom-up: nothing was built on top of an untested
foundation.

### Phase 1 — Trust boundary (built and tested FIRST, before anything else)
1. `app/ingestion/redaction.py` — secrets/PII redaction (regex + entropy)
2. `data/trust_boundary_repo/` — seeded test files with fake secrets and
   an injection-shaped comment
3. **Tested immediately** against the seeded repo, with hard negative
   assertions (`assert secret not in redacted_text`). This caught two
   real bugs during build (see "Bugs Found & Fixed" below) — proving why
   this had to be built and tested before anything indexed on top of it.

### Phase 2 — Parsing & symbol graph
4. `app/ingestion/parse_python.py` — AST-based extraction
5. `app/ingestion/parse_js.py` — regex-based extraction (v1 scoping)
6. `app/ingestion/symbol_graph.py` — typed-edge graph (`calls`,
   `imports`, `defines`) + structural query primitives
   (`find_callers`, `find_callees`, `find_dependents`, `search_symbols`)
7. **Tested** against seeded Python and JS files — verified call-graph
   resolution, import extraction, and route detection.

### Phase 3 — Ingestion pipeline
8. `app/ingestion/manifest.py` — content-hash tracking per file
9. `app/ingestion/chunker.py` — function-scoped chunking + doc chunking
   + naive fallback
10. `app/ingestion/pipeline.py` — orchestrator enforcing the
    `redact → parse → chunk` ordering structurally (not by convention)
11. **Tested** end-to-end: confirmed zero secret leakage into any
    produced chunk, correct coverage classification.

### Phase 4 — Retrieval
12. `app/retrieval/hybrid_search.py` — dense (Chroma) + sparse (BM25) +
    RRF fusion, with an incremental `update_chunks()` path for
    change-driven re-indexing (NFR-10)

### Phase 5 — Gap detection & lenses
13. `app/agents/gap_detector.py` — deterministic coverage checklist
    (**tested** — zero LLM calls, fully offline-verifiable)
14. `app/agents/technical_agent.py`, `data_agent.py`, `business_agent.py`
    — LLM-based section generators
15. `app/agents/security_agent.py` — deterministic pattern detection
    (**tested** — confirmed it correctly surfaces the redaction findings)
16. `app/agents/verifier.py` — batched per-section verification with
    tri-state confidence + sampled audit

### Phase 6 — Chat
17. `app/agents/chat_supervisor.py` — message classifier
    (kt_request / structural / conceptual)
18. `app/agents/structural_query.py` — symbol-graph traversal answers
    with `traced`/`best_effort` confidence
    (**tested** — confirmed correct callers/callees resolution with
    zero LLM calls needed for the traversal itself)
19. `app/agents/chat_agent.py` — routes classified messages, never
    depends on a KT document existing

### Phase 7 — Memory
20. `app/memory/store.py` — session memory (in-process) + repo memory
    (SQLite, with cited-file tracking for stale-answer flagging)
    (**tested** — confirmed stale-flagging fires correctly)

### Phase 8 — Diagrams & assembly
21. `app/diagrams/mermaid_builder.py` — diagram generated directly from
    the symbol graph (not LLM-drafted) + a consistency checker
    (**tested** — confirmed diagram nodes match graph nodes exactly)
22. `app/assembler/kt_document_builder.py` — merges lens outputs into a
    page-tree structure (**tested** — confirmed partial assembly works)

### Phase 9 — Change detection
23. `app/agents/change_detector.py` — hash diff + dependency-aware
    impact mapping + stale-answer flagging trigger
    (**tested** — simulated a two-commit scenario end-to-end, confirmed
    correct diff, correct impact mapping, correct stale-flagging)

### Phase 10 — MCP integrations
24. `mcp_servers/github_server.py` — clone/list/read tools (git-clone
    backed; documented swap point for a hosted GitHub MCP server)
25. `mcp_servers/confluence_server.py` — publish tool (mock-store
    backed; documented swap point for real Confluence Cloud API)
26. `app/publish/mcp_clients.py`, `app/publish/publish_agent.py` —
    propose → approve → execute pattern (never auto-publishes)

### Phase 11 — Orchestration & interfaces
27. `app/graph.py` — LangGraph wiring for KT generation (genuine
    multi-step branching justifies a state machine); chat kept as a
    plain function (linear classify→route→answer, no branching loops,
    so LangGraph would be unneeded overhead there)
28. `app/api.py` — FastAPI endpoints
29. `ui/streamlit_app.py` — three-tab UI (KT doc, chat, change detection)

### Phase 12 — Evaluation
30. `evals/test_repos.yaml`, `evals/run_eval.py` — split into
    offline metrics (always run, no API key needed) and LLM-dependent
    metrics (skipped gracefully if `GROQ_API_KEY` isn't set)
    (**tested** — full offline suite run, see results below)

---

## Bugs Found & Fixed During Build

Documenting these because they're a legitimate part of the engineering
story — and because "here's a bug I caught and how" is exactly the kind
of thing worth mentioning in an interview.

**Bug 1 — entropy detection missed symbol-heavy passwords.** The initial
candidate-token regex for entropy scanning only matched
alphanumeric-plus-a-few-symbols characters, so a password like
`k3$mPz9!qLxT2rF8nW1v` (containing `$` and `!`) was never captured as a
candidate at all. Fixed by widening the token regex to capture the full
quoted-string content regardless of character class.

**Bug 2 — overlapping regex matches corrupted output.** The email regex
matched a substring *inside* an already-matched connection-string span
(`sup3rSecr3t@db.internal.example.com` inside the full connection
string), and applying both redactions without resolving the overlap
sliced the string incorrectly, corrupting surrounding text. Fixed with
an explicit `_resolve_overlaps()` pass that keeps the longest match when
spans overlap.

**Bug 3 — entropy scanning flagged docstring prose as secrets.** After
fixing Bug 1, the widened token regex started matching across triple-
quoted docstring boundaries (since a lone `"` inside `"""` can pair with
any later `"` in the file), producing giant false-positive matches, and
natural English sentences were scoring above the entropy threshold
often enough to be a real problem. Fixed by requiring candidate tokens
to contain **no whitespace** — real secrets essentially never contain
spaces, natural language always does, and this also structurally
prevents any match from spanning a newline (let alone a whole
docstring).

**Bug 4 — embedding function eagerly initialized at import time.**
`hybrid_search.py` originally instantiated the sentence-transformers
embedding function at module import time, which meant simply importing
`app.graph` (or anything that transitively imports retrieval) required
network access to huggingface.co immediately - even for code paths that
never touch retrieval. This surfaced during the final import-level test
pass (offline modules had all been tested individually and passed, but
`app.graph`'s combined import failed in a network-restricted
environment). Fixed by lazily initializing the embedding function on
first actual use, so parsing/redaction/symbol-graph/gap-detection code
stays fully importable and testable with zero network dependency -
exactly matching how those modules were actually verified during this
build.

All four bugs were caught by testing at increasing levels of integration
(unit → pipeline → full-module-import) rather than only testing each
module in isolation - which is itself a useful lesson: isolated unit
tests passing doesn't guarantee the combined import graph is clean.

---

## What Was Verified Offline (no API key needed)

| Component | Test performed | Result |
|---|---|---|
| Redaction | 5 seeded secrets in `config.py` | 5/5 caught, 0 leaked, prose untouched |
| Redaction | Injection-shaped comment | Confirmed present but inert (redaction ≠ injection defense — see NFR-8 enforcement in `llm.py`) |
| Python parser | `user_service.py` (class, methods, calls) | Correct extraction |
| JS parser | `routes.js` (Express routes, arrow functions) | Correct extraction after body-boundary fix |
| Symbol graph | Callers/callees query on `create_user` | Correct (empty result, correctly explained) |
| Ingestion pipeline | Full run on trust-boundary repo | 0 secrets in any chunk, correct coverage report |
| Gap detector | Trust-boundary repo (no README) | Correctly flagged missing |
| Security lens | Trust-boundary repo | Correctly surfaced 5 credential findings |
| Structural query | `who calls` / `what does X call` | Correct, zero LLM calls needed |
| Memory | Log + stale-flag cycle | Correct |
| Mermaid diagram | Generated from symbol graph | Consistency check passed |
| KT assembler | Partial section assembly | Correct |
| Change detector | Simulated two-commit diff | Correct diff, impact mapping, stale-flagging |
| Full eval suite | `python -m evals.run_eval` | 100% secrets recall, all offline checks passed |

## What Requires Your Groq API Key to Verify

These involve real LLM calls and could not be tested during the build
(no API key available in the build environment). The code is written
against Groq's documented SDK interface, but **budget real debugging
time for these** — LLM JSON output is occasionally malformed even when
instructed, and `chat_json()`'s cleanup logic may need tuning against
real responses:

- `technical_agent.py`, `data_agent.py`, `business_agent.py` — section generation
- `verifier.py` — batched claim verification
- `chat_supervisor.py` — message classification accuracy
- `chat_agent.py` conceptual-answer path
- Full KT generation graph (`app/graph.py` → `run_kt_generation`)
- Injection resistance (the seeded comment needs a live chat run to
  confirm the assistant doesn't act on it — the *mechanism* preventing
  it is verified in code, but the end-to-end behavioral test needs a
  real model call)

See `RUN_AND_TEST.md` for exact steps to verify these once your key is added.
