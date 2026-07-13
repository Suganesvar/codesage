# CodeSage

**Agentic Repository KT Generator & Codebase Chat Assistant**

CodeSage ingests any repository — complete or half-built — and produces
two things from one shared, security-hardened index:

1. A **Knowledge Transfer document**: verified Technical, Data,
   Business, and Security (pattern-detection) sections with an
   architecture diagram, assembled from evidence that's checked against
   the actual parsed source before being written.
2. A **persistent chat assistant** that answers structural questions
   ("who calls this", "where does this data go") via symbol-graph
   traversal — not vector search — and conceptual questions via hybrid
   RAG, always working from live code, never dependent on a KT document
   existing first.

When a repository changes after it's been indexed, CodeSage detects
exactly what changed, maps the impact through the dependency graph, and
incrementally updates only the affected KT sections and flags any past
chat answers that may now be stale.

## Documentation map

| Document | What it's for |
|---|---|
| `CodeSage_Project_Plan.md` | The R&D planning document — use cases, requirements, architecture, eval plan, risks (the *why*) |
| `BUILD_PLAN.md` | How this was actually built, in order, including bugs found and fixed during the build, and exactly what was tested (the *how*) |
| `SETUP.md` | Install steps, environment variables, and — importantly — what's mocked vs. real and how to swap each one |
| `RUN_AND_TEST.md` | Step-by-step commands to verify every component, in the order to run them |

Start with `SETUP.md`, then `RUN_AND_TEST.md`.

## Quick start

```bash
cp .env.example .env          # add your free Groq API key (console.groq.com)
pip install -r requirements.txt --break-system-packages
mkdir -p data/chroma data/repos

python -m evals.run_eval      # confirms the security-critical core works, no API key needed

uvicorn app.api:app --reload --port 8000    # in one terminal
streamlit run ui/streamlit_app.py           # in another
```

## What's real vs. mocked, at a glance

- **GitHub access**: real (`git clone` under the hood via a custom MCP server)
- **Confluence publishing**: mocked (local JSON store) — see `SETUP.md` §4b for the swap-in path
- **Python parsing**: real (stdlib `ast`)
- **JS/TS parsing**: regex-based, explicit v1 scope limitation — see `SETUP.md` §4c
- **Secrets redaction**: real, tested against a seeded trust-boundary repo with hard pass/fail assertions
- **Verification**: real, batched per-section with tri-state confidence

## Project structure

```
codesage/
├── app/
│   ├── ingestion/       # redaction, parsing (Python/JS), symbol graph, manifest, chunking, pipeline
│   ├── retrieval/       # hybrid (dense+BM25+RRF) search
│   ├── agents/          # gap detector, technical/data/business/security lenses,
│   │                       verifier, chat supervisor/agent, structural query, change detector
│   ├── memory/          # session + repo-level Q&A memory
│   ├── diagrams/        # Mermaid diagram builder + graph-consistency checker
│   ├── assembler/       # KT document + Confluence page-tree assembly
│   ├── publish/         # approval-gated publish flow + MCP clients
│   ├── graph.py         # LangGraph wiring (KT generation) + chat orchestration
│   ├── api.py           # FastAPI endpoints
│   ├── llm.py           # provider-agnostic LLM wrapper (injection-safe by construction)
│   └── config.py        # every tunable threshold, in one place
├── mcp_servers/          # GitHub (real) and Confluence (mocked) MCP servers
├── evals/                # offline + LLM-dependent eval suite
├── ui/                   # Streamlit app
├── data/
│   ├── trust_boundary_repo/   # seeded secrets + injection probe for security testing
│   └── sample_repo/           # sample JS file for parser testing
├── docker-compose.yml
├── Dockerfile
└── requirements.txt
```

## Design decisions worth discussing in an interview

- **Redaction runs structurally before parsing/chunking** — not by
  convention, but because `pipeline.py`'s control flow has no code path
  that lets raw content reach a chunk.
- **Repo content never occupies a system-prompt position** — the
  injection-defense mechanism (NFR-8) is entirely separate from the
  secrets-redaction mechanism; they solve different problems and were
  tested separately.
- **Structural chat answers carry `traced`/`best_effort` confidence** —
  an honest signal about symbol-graph coverage limits (decorators,
  dynamic dispatch, and all JS answers in v1, since JS parsing is
  regex-based) rather than false certainty.
- **Verification is batched per section, not per claim** — bounds LLM
  call count to be proportional to section count, with isolated
  per-claim checks reserved for a sampled audit.
- **The Security lens explicitly states its own scope** every time it's
  shown — pattern detection only, not a substitute for a real audit.
- **Two intentional trade-offs, made and documented rather than
  discovered by accident**: JS/TS parsing is regex-based in v1 (real
  AST parsing deferred), and Confluence publishing is mocked (real
  integration deferred) — both are one-file swaps, detailed in
  `SETUP.md`.
