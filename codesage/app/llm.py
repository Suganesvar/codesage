"""
Thin wrapper around the Groq client. Every agent calls the LLM through
this file so swapping providers later (Groq -> OpenAI -> Anthropic) is a
one-file change.

NFR-8 is enforced starting here: `chat()` and `chat_json()` always place
untrusted repo content in the USER message, never the system message.
Callers must not concatenate repo content into the `system` argument.
"""
import json
import time

from groq import Groq

from app.config import settings

_client = Groq(api_key=settings.groq_api_key) if settings.groq_api_key else None


def chat(system: str, user: str, temperature: float | None = None) -> tuple[str, dict]:
    if _client is None:
        raise RuntimeError(
            "GROQ_API_KEY not set. Copy .env.example to .env and add your key "
            "from https://console.groq.com"
        )
    t0 = time.time()
    resp = _client.chat.completions.create(
        model=settings.llm_model,
        temperature=temperature if temperature is not None else settings.llm_temperature,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    latency_ms = (time.time() - t0) * 1000
    content = resp.choices[0].message.content
    usage = resp.usage
    return content, {
        "latency_ms": latency_ms,
        "input_tokens": usage.prompt_tokens if usage else None,
        "output_tokens": usage.completion_tokens if usage else None,
        "model": settings.llm_model,
    }


def chat_json(system: str, user: str, temperature: float | None = None) -> tuple[dict, dict]:
    json_system = (
        system
        + "\n\nRespond with ONLY valid JSON. No prose, no markdown code "
        "fences, no explanation outside the JSON object."
    )
    raw, meta = chat(json_system, user, temperature=temperature)
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:]
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise ValueError(f"Model did not return valid JSON: {raw[:300]}") from e
    return parsed, meta
