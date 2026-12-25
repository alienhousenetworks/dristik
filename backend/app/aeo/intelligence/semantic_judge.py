"""Shared Dense Semantic Retrieval & LLM/NLI Judge for AEO Intelligence.

Provides:
- Dense embedding retrieval via `app.aeo.semantic_quality.compute_question_embeddings`
  (OpenAI `text-embedding-3-small` or Gemini `text-embedding-004`), with a clean
  TF-IDF cosine similarity fallback when no embedding API key is configured.
- Strict JSON LLM/NLI judge via configured OpenAI, Gemini, Groq, or Anthropic
  API keys. Returns `(None, None)` when unconfigured or unreachable — never
  fabricates LLM verdicts.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Protocol, Tuple

import httpx

from app.aeo.semantic_quality import compute_question_embeddings

_WORD_RE = re.compile(r"[a-z0-9]+")
# Content-hash embedding cache: sha256(text) -> (vector, provider_label)
_EMBEDDING_CACHE: Dict[str, Tuple[List[float], str]] = {}
_EMBEDDING_CACHE_MAX = 5000


class IntelligenceProvider(Protocol):
    """Provider-agnostic 3-tier intelligence interface (Deterministic / Lightweight / Reasoning)."""

    def embed(self, texts: List[str]) -> Tuple[Optional[List[List[float]]], Optional[str]]: ...
    def judge_json(self, system_prompt: str, user_prompt: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]: ...


def cached_compute_embeddings(texts: List[str]) -> Tuple[Optional[List[List[float]]], Optional[str]]:
    """Compute embeddings with SHA-256 content-hash caching so unchanged passages are never re-embedded."""
    if not texts:
        return None, None
    hashes = [hashlib.sha256((t or "").strip()[:512].encode("utf-8")).hexdigest() for t in texts]
    # Work on a local copy: another thread may trim the shared cache at any time.
    known = {h: entry for h in hashes if (entry := _EMBEDDING_CACHE.get(h)) is not None}
    missing = [i for i, h in enumerate(hashes) if h not in known]
    if missing:
        vecs, provider = compute_question_embeddings([texts[i] for i in missing])
        if vecs and provider and any(p != provider for _, p in known.values()):
            # Vectors from different models cannot be compared, so the older ones are computed again.
            known, missing = {}, list(range(len(texts)))
            vecs, provider = compute_question_embeddings(list(texts))
        if not vecs or not provider or len(vecs) != len(missing):
            return None, None
        if len(_EMBEDDING_CACHE) > _EMBEDDING_CACHE_MAX:
            _EMBEDDING_CACHE.clear()
        for idx, vec in zip(missing, vecs, strict=True):
            known[hashes[idx]] = _EMBEDDING_CACHE[hashes[idx]] = (vec, provider)
    return [known[h][0] for h in hashes], known[hashes[0]][1]


def hybrid_retrieve_passages(
    queries: List[str],
    documents: List[str],
    top_k: int = 5,
    rrf_k: int = 60,
    use_embeddings: bool = True,
) -> Tuple[List[List[Tuple[int, float]]], str]:
    """Hybrid retrieval fusing TF-IDF lexical ranking and dense embedding ranking via Reciprocal Rank Fusion (RRF).

    Returns `(ranked_per_query, retrieval_mode)` where each entry is a list of
    `(doc_index, fused_score)` sorted descending up to `top_k`.
    """
    if not queries or not documents:
        return [[] for _ in queries], "EMPTY_INPUT"

    lex_matrix = tfidf_cosine_matrix(queries, documents)
    dense_matrix: Optional[List[List[float]]] = None
    mode = "TFIDF_COSINE_FALLBACK"

    if use_embeddings and (len(queries) + len(documents)) <= 100:
        vecs, provider = cached_compute_embeddings(queries + documents)
        if vecs and provider and len(vecs) == len(queries) + len(documents):
            q_vecs = vecs[: len(queries)]
            d_vecs = vecs[len(queries) :]
            dense_matrix = [
                [max(0.0, cosine_similarity(qv, dv)) for dv in d_vecs]
                for qv in q_vecs
            ]
            mode = f"HYBRID_RRF_{provider}"

    results: List[List[Tuple[int, float]]] = []
    for qi in range(len(queries)):
        lex_ranked = sorted(range(len(documents)), key=lambda di: lex_matrix[qi][di], reverse=True)
        rrf_scores: Dict[int, float] = {di: 1.0 / (rrf_k + rank + 1) for rank, di in enumerate(lex_ranked)}

        if dense_matrix is not None:
            dense_ranked = sorted(range(len(documents)), key=lambda di: dense_matrix[qi][di], reverse=True)
            for rank, di in enumerate(dense_ranked):
                rrf_scores[di] = rrf_scores.get(di, 0.0) + 1.0 / (rrf_k + rank + 1)

        top = sorted(rrf_scores.items(), key=lambda kv: kv[1], reverse=True)[:top_k]
        results.append(top)

    return results, mode


def _tokenize(text: str) -> List[str]:
    return [w for w in _WORD_RE.findall((text or "").lower()) if len(w) > 1]


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def tfidf_cosine_matrix(queries: List[str], documents: List[str]) -> List[List[float]]:
    """Compute TF-IDF cosine similarity between each query and each document."""
    if not queries or not documents:
        return [[0.0] * len(documents) for _ in queries]

    corpus_tokens = [_tokenize(q) for q in queries] + [_tokenize(d) for d in documents]
    n_docs = len(corpus_tokens)
    df: Counter = Counter()
    for toks in corpus_tokens:
        for t in set(toks):
            df[t] += 1

    idf = {t: math.log((n_docs + 1) / (count + 1)) + 1.0 for t, count in df.items()}

    def _vec(toks: List[str]) -> Dict[str, float]:
        tf = Counter(toks)
        total = max(1, len(toks))
        return {t: (c / total) * idf.get(t, 1.0) for t, c in tf.items()}

    q_vecs = [_vec(toks) for toks in corpus_tokens[: len(queries)]]
    d_vecs = [_vec(toks) for toks in corpus_tokens[len(queries) :]]

    def _sparse_cos(a: Dict[str, float], b: Dict[str, float]) -> float:
        if not a or not b:
            return 0.0
        common = set(a.keys()) & set(b.keys())
        if not common:
            return 0.0
        dot = sum(a[k] * b[k] for k in common)
        na = math.sqrt(sum(v * v for v in a.values()))
        nb = math.sqrt(sum(v * v for v in b.values()))
        return dot / (na * nb) if na and nb else 0.0

    return [[_sparse_cos(qv, dv) for dv in d_vecs] for qv in q_vecs]


def semantic_rank_passages(
    queries: List[str],
    documents: List[str],
    use_embeddings: bool = True,
) -> Tuple[List[List[float]], str]:
    """Return `(similarity_matrix, retrieval_mode)` for queries vs documents.

    Uses real dense embeddings when configured; falls back to TF-IDF cosine
    similarity when offline or unconfigured.
    """
    if not queries or not documents:
        return [[0.0] * len(documents) for _ in queries], "EMPTY_INPUT"

    if use_embeddings and (len(queries) + len(documents)) <= 100:
        vecs, provider = cached_compute_embeddings(queries + documents)
        if vecs and provider and len(vecs) == len(queries) + len(documents):
            q_vecs = vecs[: len(queries)]
            d_vecs = vecs[len(queries) :]
            matrix = [
                [max(0.0, cosine_similarity(qv, dv)) for dv in d_vecs]
                for qv in q_vecs
            ]
            return matrix, provider

    return tfidf_cosine_matrix(queries, documents), "TFIDF_COSINE_FALLBACK"


def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
    return None


def llm_judge_json(
    system_prompt: str,
    user_prompt: str,
    timeout: float = 15.0,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Run a strict JSON LLM/NLI judge using configured provider keys.

    Checks OpenAI, Gemini, and Groq in order. Returns `(parsed_json, provider_label)`
    on success, or `(None, None)` if no key is configured or the call fails.
    """
    openai_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if openai_key:
        try:
            with httpx.Client(timeout=timeout) as http:
                resp = http.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {openai_key}", "Content-Type": "application/json"},
                    json={
                        "model": os.getenv("AEO_JUDGE_MODEL", "gpt-4o-mini"),
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                )
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = _extract_json_object(content)
                if parsed is not None:
                    return parsed, "OPENAI_LLM_JUDGE"
        except Exception:
            pass

    gemini_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if gemini_key:
        try:
            model = os.getenv("AEO_GEMINI_JUDGE_MODEL", "gemini-2.0-flash")
            with httpx.Client(timeout=timeout) as http:
                resp = http.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}",
                    json={
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "contents": [{"parts": [{"text": user_prompt}]}],
                        "generationConfig": {
                            "temperature": 0.0,
                            "responseMimeType": "application/json",
                        },
                    },
                )
            if resp.status_code == 200:
                candidates = resp.json().get("candidates") or []
                if candidates:
                    content = candidates[0]["content"]["parts"][0]["text"]
                    parsed = _extract_json_object(content)
                    if parsed is not None:
                        return parsed, "GEMINI_LLM_JUDGE"
        except Exception:
            pass

    groq_key = (os.getenv("GROQ_API_KEY") or "").strip()
    if groq_key:
        try:
            with httpx.Client(timeout=timeout) as http:
                resp = http.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                    json={
                        "model": os.getenv("AEO_GROQ_JUDGE_MODEL", "llama-3.3-70b-versatile"),
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                )
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = _extract_json_object(content)
                if parsed is not None:
                    return parsed, "GROQ_LLM_JUDGE"
        except Exception:
            pass

    return None, None
