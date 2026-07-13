# CodeSage — Setup Guide

Everything you need to install, configure, and get running, plus exactly
what to swap out to move from the demo/mock pieces to real integrations.

---

## 1. Prerequisites

| Requirement | Why | Where to get it |
|---|---|---|
| Python 3.11+ | Runtime | https://www.python.org/downloads/ |
| `git` CLI | The GitHub MCP server shells out to `git clone` | Usually preinstalled; https://git-scm.com if not |
| A free Groq API key | Powers all LLM calls (generation, verification, classification) | https://console.groq.com — free tier, no credit card required |
| Docker + Docker Compose (optional) | If you want the one-command full-stack run | https://docs.docker.com/get-docker/ |

You do **not** need a real GitHub token or Confluence account to run the
full demo — see Section 4 for what's mocked and how to swap it later.

---

## 2. Install

```bash
# from the project root
cp .env.example .env
```

Open `.env` and set:
```
GROQ_API_KEY=your_actual_key_here
```

Then install Python dependencies:

```bash
pip install -r requirements.txt --break-system-packages
```

(`--break-system-packages` is needed on some systems, e.g. Debian/Ubuntu
with an externally-managed Python. Omit it if you're using a virtualenv,
which is recommended: `python -m venv .venv && source .venv/bin/activate`
first.)

---

## 3. Required environment variables (all in `.env.example`)

| Variable | Required? | Default | Purpose |
|---|---|---|---|
| `GROQ_API_KEY` | **Yes** | none | LLM calls. Get one free at console.groq.com |
| `CODESAGE_LLM_MODEL` | No | `llama-3.1-8b-instant` | Swap to any Groq-hosted model, or change `app/llm.py` to point at OpenAI/Anthropic instead |
| `CODESAGE_CLONE_DIR` | No | `./data/repos` | Where cloned repos are stored locally |
| `CODESAGE_CHROMA_PATH` | No | `./data/chroma` | Vector index storage |
| `CODESAGE_MANIFEST_DB` | No | `./data/manifest.db` | Change-detection hash manifest |
| `CODESAGE_MEMORY_DB` | No | `./data/memory.db` | Chat Q&A history |
| `CODESAGE_API_BASE` | No | `http://localhost:8000` | Used by the Streamlit UI to reach the API |

No other API keys are required for the full v1 demo to run.

---

## 4. What's mocked vs. real, and how to swap each one

CodeSage ships with two things intentionally mocked so the whole system
is runnable by anyone with zero paid accounts beyond the free Groq key.
Both are built as real MCP servers with the correct tool interface, so
swapping the implementation is a contained, single-file change.

### 4a. GitHub access — currently real (not mocked)
`mcp_servers/github_server.py` does a real `git clone --depth 1` of
whatever public repo URL you give it. This is genuinely functional,
not a stub — no swap needed unless you want to move to a hosted GitHub
MCP server for private-repo access or richer metadata (PR history,
issues). If you do:
- Replace the tool implementations in `mcp_servers/github_server.py`
  with calls to the hosted GitHub MCP server's tools
- `app/publish/mcp_clients.py`'s `clone_repo()` interface stays the same
  — no changes needed above that layer

### 4b. Confluence publishing — currently MOCKED
`mcp_servers/confluence_server.py` writes to a local JSON file
(`mcp_servers/confluence_mock_store.json`) instead of a real Confluence
space. **This is the one piece you should replace before this is a real
product**, not just a portfolio demo. To swap it:

1. Get a Confluence Cloud API token (https://id.atlassian.com/manage-profile/security/api-tokens)
2. Rewrite `publish_page_tree()` in `mcp_servers/confluence_server.py` to:
   - Convert the incoming Markdown `content` to Confluence Storage
     Format (XHTML) — there are existing `markdown-to-confluence`
     Python packages, or write a small converter
   - For any Mermaid code fences: render to PNG via `mermaid-cli`
     (`npm install -g @mermaid-js/mermaid-cli`) and attach as an image,
     referenced from the XHTML — **do not assume the target space has
     the Mermaid macro installed** (this was a specific recommendation
     from the plan's R&D review)
   - Call the real Confluence REST API
     (`POST /wiki/rest/api/content`) with your API token
3. Nothing in `app/publish/publish_agent.py` or the approval-gating flow
   needs to change — the propose→approve→execute pattern is unaffected

### 4c. JS/TS parsing — currently regex-based (documented v1 limitation)
`app/ingestion/parse_js.py` is intentionally NOT using a real AST parser
for v1 (see the plan's locked scoping decision, Section 7.1). To upgrade
to `tree-sitter`-based parsing:
1. `pip install tree-sitter tree-sitter-languages`
2. Rewrite `parse_js_file()` to build a tree-sitter parse tree and walk
   it for functions/classes/imports, following the same `ParsedFile`
   return shape `parse_python.py` uses, so nothing downstream (symbol
   graph, chunker) needs to change
3. Once this is done, update `structural_query.py`'s
   `_confidence_for_node()` to stop automatically downgrading all JS
   answers to `best_effort` — real AST parsing should get the same
   `traced` confidence Python gets (once you're confident in its
   accuracy)

---

## 5. Optional but recommended: MLflow

The plan calls for MLflow experiment tracking. It's included in
`requirements.txt` and wired into `docker-compose.yml` (port 5000), but
`evals/run_eval.py` doesn't currently log to it (the eval runner focuses
on the offline metrics that don't need a key — see `RUN_AND_TEST.md`).
If you want experiment tracking once you add real eval QA pairs:

```python
import mlflow
mlflow.set_experiment("codesage-evals")
with mlflow.start_run():
    mlflow.log_metric("secrets_recall", 1.0)
    # ... etc
```

---

## 6. Datasets — what's included, what you should add

**Included** (for the trust-boundary and parsing smoke tests):
- `data/trust_boundary_repo/` — seeded fake secrets + injection probe
- `data/sample_repo/src/routes.js` — sample Express file for JS parser testing

**You need to add** before running the full eval suite (Section 9.1 of
the project plan):
- 3-4 real public GitHub repos, covering: a well-documented one, a
  sparse/no-README one, one with a non-trivial ORM/data layer, and the
  same repo sampled at two different commits (clone it twice, modify
  one file in the second copy, or use two actual tags/commits)
- Add each to `evals/test_repos.yaml` following the existing format
- Hand-write 5-10 QA pairs per repo (question + expected answer) for the
  chat-accuracy metrics once you're ready to test with your API key

---

## 7. Quick command reference

```bash
# one-time setup
cp .env.example .env                          # then edit in your GROQ_API_KEY
pip install -r requirements.txt --break-system-packages

# run offline eval suite (no API key needed)
python -m evals.run_eval

# run the API
uvicorn app.api:app --reload --port 8000

# run the UI (separate terminal)
streamlit run ui/streamlit_app.py

# or run everything via Docker
docker-compose up --build
```

See `RUN_AND_TEST.md` for the full walkthrough with expected outputs.
