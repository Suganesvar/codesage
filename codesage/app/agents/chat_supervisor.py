"""
Chat Supervisor (FR-8a, FR-8b): the first stop for every chat message.
Classifies into:
  - "kt_request": user wants a full project explanation generated
  - "structural": "who calls X", "where does this data go" - answered
    via symbol graph traversal, not vector search
  - "conceptual": "how does auth work" - answered via hybrid RAG

This classification is what makes chat genuinely code-native rather
than a thin wrapper around "always do RAG."
"""
from app.llm import chat_json

CLASSIFY_SYSTEM = """You classify a user's message about a codebase into \
exactly one category:

- "kt_request": the user wants a full project explanation/KT document \
generated (e.g. "generate a KT for this project", "explain the whole \
project", "document this repo")
- "structural": the question is about code structure/relationships - \
who calls a function, what a function calls, where data gets passed, \
what would break if something changes (e.g. "who calls processPayment", \
"why is this function used", "where does this data go after this \
function returns it")
- "conceptual": the question is about how something works at a higher \
level, not a specific structural trace (e.g. "how does auth work", \
"what does this service do", "explain the caching strategy")

Return JSON: {"category": "kt_request" | "structural" | "conceptual", \
"reasoning": "<one sentence>"}"""


def classify_message(message: str) -> dict:
    result, meta = chat_json(CLASSIFY_SYSTEM, message)
    result["_meta"] = meta
    return result
