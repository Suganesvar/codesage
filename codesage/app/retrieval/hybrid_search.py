"""
Hybrid retrieval: dense (ChromaDB) + sparse (BM25) over the chunks
produced by the ingestion pipeline, fused with Reciprocal Rank Fusion.
Same pattern used in the Sentinel project - RRF avoids the scale
mismatch between cosine similarity and BM25 scores.
"""
import pickle

import chromadb
from chromadb.utils import embedding_functions
from rank_bm25 import BM25Okapi

from app.config import settings

_embed_fn = None


def _get_embed_fn():
    """
    Lazy-initialized: the sentence-transformers model requires a
    (one-time) download from huggingface.co on first use. Initializing
    this at import time would mean simply importing this module - even
    for code that never calls retrieval - requires network access,
    which is unnecessarily fragile. Deferring until first actual use
    means offline-testable modules (parsing, redaction, symbol graph,
    gap detection, etc.) stay fully importable with zero network
    dependency, exactly as verified during the build.
    """
    global _embed_fn
    if _embed_fn is None:
        _embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=settings.embedding_model
        )
    return _embed_fn


def get_collection(repo_id: str):
    client = chromadb.PersistentClient(
        path=f"{settings.chroma_path}/{repo_id}",
        settings=chromadb.Settings(anonymized_telemetry=False),
    )
    return client.get_or_create_collection(name="codesage_chunks", embedding_function=_get_embed_fn())


def index_chunks(repo_id: str, chunks: list[dict]) -> None:
    """Builds/rebuilds both the dense and sparse indexes for a repo."""
    if not chunks:
        return

    collection = get_collection(repo_id)
    existing = collection.get()
    if existing["ids"]:
        collection.delete(ids=existing["ids"])

    collection.add(
        ids=[c["id"] for c in chunks],
        documents=[c["text"] for c in chunks],
        metadatas=[{"source": c["source"], "kind": c["kind"], "symbol": c.get("symbol") or ""} for c in chunks],
    )

    tokenized = [c["text"].lower().split() for c in chunks]
    bm25 = BM25Okapi(tokenized)
    with open(f"{settings.chroma_path}/{repo_id}_bm25.pkl", "wb") as f:
        pickle.dump({"bm25": bm25, "chunks": chunks}, f)


def update_chunks(repo_id: str, chunks_to_upsert: list[dict], ids_to_remove: list[str]) -> None:
    """
    Incremental update (NFR-10): removes stale chunk ids and upserts new
    ones, without rebuilding the whole index. Used by the Change Detector
    so a single-file change doesn't require re-embedding the entire repo.
    """
    collection = get_collection(repo_id)
    if ids_to_remove:
        existing_ids = set(collection.get()["ids"])
        to_delete = [i for i in ids_to_remove if i in existing_ids]
        if to_delete:
            collection.delete(ids=to_delete)

    if chunks_to_upsert:
        collection.upsert(
            ids=[c["id"] for c in chunks_to_upsert],
            documents=[c["text"] for c in chunks_to_upsert],
            metadatas=[{"source": c["source"], "kind": c["kind"], "symbol": c.get("symbol") or ""} for c in chunks_to_upsert],
        )

    # BM25 has no incremental API - rebuild from the full current
    # collection state. Cheaper than re-embedding (no LLM/embedding calls),
    # so this is an acceptable cost for the sparse side only.
    all_data = collection.get()
    all_chunks = [
        {"id": i, "text": d, "source": m["source"], "kind": m["kind"], "symbol": m.get("symbol")}
        for i, d, m in zip(all_data["ids"], all_data["documents"], all_data["metadatas"])
    ]
    tokenized = [c["text"].lower().split() for c in all_chunks]
    bm25 = BM25Okapi(tokenized) if tokenized else None
    with open(f"{settings.chroma_path}/{repo_id}_bm25.pkl", "wb") as f:
        pickle.dump({"bm25": bm25, "chunks": all_chunks}, f)


def _dense_search(repo_id: str, query: str, top_k: int) -> list[dict]:
    collection = get_collection(repo_id)
    if collection.count() == 0:
        return []
    results = collection.query(query_texts=[query], n_results=min(top_k, collection.count()))
    out = []
    for i in range(len(results["ids"][0])):
        out.append({
            "id": results["ids"][0][i],
            "text": results["documents"][0][i],
            "source": results["metadatas"][0][i]["source"],
            "symbol": results["metadatas"][0][i].get("symbol"),
            "dense_score": 1 - results["distances"][0][i],
        })
    return out


def _sparse_search(repo_id: str, query: str, top_k: int) -> list[dict]:
    try:
        with open(f"{settings.chroma_path}/{repo_id}_bm25.pkl", "rb") as f:
            data = pickle.load(f)
    except FileNotFoundError:
        return []
    bm25 = data["bm25"]
    chunks = data["chunks"]
    if bm25 is None:
        return []
    scores = bm25.get_scores(query.lower().split())
    ranked = sorted(zip(chunks, scores), key=lambda x: x[1], reverse=True)[:top_k]
    return [
        {"id": c["id"], "text": c["text"], "source": c["source"], "symbol": c.get("symbol"), "sparse_score": float(s)}
        for c, s in ranked if s > 0
    ]


def _rrf(dense: list[dict], sparse: list[dict], k: int) -> list[dict]:
    scores: dict[str, float] = {}
    lookup: dict[str, dict] = {}
    for rank, item in enumerate(dense):
        scores[item["id"]] = scores.get(item["id"], 0) + 1 / (k + rank + 1)
        lookup[item["id"]] = item
    for rank, item in enumerate(sparse):
        scores[item["id"]] = scores.get(item["id"], 0) + 1 / (k + rank + 1)
        lookup.setdefault(item["id"], item)
    fused = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return [{**lookup[cid], "rrf_score": s} for cid, s in fused]


def hybrid_retrieve(repo_id: str, query: str) -> list[dict]:
    dense = _dense_search(repo_id, query, settings.dense_top_k)
    sparse = _sparse_search(repo_id, query, settings.sparse_top_k)
    fused = _rrf(dense, sparse, settings.rrf_k)
    return fused[: settings.fused_top_k]
