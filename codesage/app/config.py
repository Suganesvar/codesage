"""
Central configuration for CodeSage. Every tunable threshold lives here so
it's easy to find, justify, and adjust without hunting through modules.
"""
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


@dataclass
class Settings:
    # --- LLM ---
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    llm_model: str = os.getenv("CODESAGE_LLM_MODEL", "llama-3.1-8b-instant")
    llm_temperature: float = 0.1

    # --- Embeddings ---
    embedding_model: str = "all-MiniLM-L6-v2"

    # --- Ingestion ---
    max_file_size_bytes: int = 300_000          # skip/truncate huge generated files
    large_file_threshold_chars: int = 8_000      # FR-6b: files above this get split
    clone_dir: str = os.getenv("CODESAGE_CLONE_DIR", "./data/repos")

    # --- Chunking ---
    chunk_size: int = 800
    chunk_overlap: int = 100

    # --- Retrieval ---
    dense_top_k: int = 8
    sparse_top_k: int = 8
    fused_top_k: int = 6
    rrf_k: int = 60

    # --- Redaction (FR-2a) ---
    entropy_threshold: float = 4.1        # Shannon entropy above this -> flagged
                                            # (measured: real secrets ~4.3-4.7,
                                            # single space-free English words stay
                                            # well below this; tuned against the
                                            # trust-boundary seeded test data)
    entropy_min_token_len: int = 16       # only score tokens at least this long
    redaction_marker_format: str = "[REDACTED_{kind}]"

    # --- Verification (FR-6, NFR-9) ---
    verification_mode: str = "batched_per_section"  # vs "per_claim" (sampled audit only)
    sampled_audit_fraction: float = 0.15             # 15% of claims get an isolated re-check

    # --- Gap detection thresholds (FR-4) ---
    readme_thin_char_threshold: int = 500   # README shorter than this = "thin"

    # --- Change detection (FR-11, NFR-10) ---
    # how many hops through the symbol graph to trace when mapping impact
    impact_trace_max_hops: int = 2

    # --- Symbol graph confidence (FR-7a) ---
    # patterns that reduce confidence from "traced" to "best-effort"
    low_confidence_patterns: tuple = (
        "decorator", "dynamic_dispatch", "getattr", "higher_order_function",
    )

    # --- Storage paths ---
    chroma_path: str = os.getenv("CODESAGE_CHROMA_PATH", "./data/chroma")
    manifest_db_path: str = os.getenv("CODESAGE_MANIFEST_DB", "./data/manifest.db")
    memory_db_path: str = os.getenv("CODESAGE_MEMORY_DB", "./data/memory.db")

    # --- Supported languages (locked scoping decision, Section 7.1 of plan) ---
    python_extensions: tuple = (".py",)
    js_extensions: tuple = (".js", ".jsx", ".ts", ".tsx")
    doc_extensions: tuple = (".md", ".rst", ".txt")


settings = Settings()
