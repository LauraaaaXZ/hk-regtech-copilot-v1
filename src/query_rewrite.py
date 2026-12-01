"""Approach 2: rewrite a business scenario into compliance-officer search queries.

Keyword retrieval only finds what the scenario mentions. A compliance officer also
asks about things the business left out (approvals, technology, disclosure). We ask
an LLM to write those questions in English (the language of the circulars), then
retrieve for each question and merge the results.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_PATH = BASE_DIR / "data" / "eval" / "rewrite_cache.json"

# A generic checklist that applies to any financial product, not tuned to one case.
REWRITE_PROMPT = """You are a Hong Kong financial compliance officer (SFC / HKMA).
Read the business scenario and write 6-8 short English search queries for the
regulatory requirements a compliance officer would need to check.

Cover the business's explicit plans AND issues it did not mention, across:
product classification; investor eligibility (professional vs retail);
licensing, authorisation and regulator approval; technology and custody risk;
disclosure to investors; distribution channel; use of AI and customer data.

Output only the queries, one per line, no numbering, no explanations.

Scenario:
{scenario}"""


def _call_ollama(prompt: str, model: str) -> str:
    url = os.getenv("OLLAMA_URL", "http://localhost:11434/api/chat")
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,  # qwen3 otherwise spends tokens on hidden reasoning
        "options": {"temperature": 0},  # deterministic-ish, so evals are comparable
    }
    resp = requests.post(url, json=payload, timeout=300)
    resp.raise_for_status()
    return resp.json()["message"]["content"]


def generate_queries(
    scenario: str,
    backend: str = "hkubs_gateway",
    model: str = "",
    use_cache: bool = True,
) -> list[str]:
    """Return compliance search queries for the scenario, cached by (backend, model, scenario).

    Caching makes evals reproducible and avoids spending gateway quota on reruns.
    """
    key = hashlib.sha256(f"{backend}:{model}\n{scenario}".encode("utf-8")).hexdigest()[:16]
    cache: dict[str, Any] = {}
    if use_cache and CACHE_PATH.exists():
        cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        if key in cache:
            return cache[key]["queries"]

    prompt = REWRITE_PROMPT.format(scenario=scenario)
    if backend == "hkubs_gateway":
        from analyzer import call_hkubs_gateway

        raw, used_model = call_hkubs_gateway(
            "You write concise regulatory search queries.", prompt, model=model, max_tokens=512
        )
    elif backend == "ollama":
        used_model = model or "qwen3:4b"
        raw = _call_ollama(prompt, used_model)
    else:
        raise ValueError(f"Unsupported backend: {backend}")
    raw = re.sub(r"(?s)<think>.*?</think>", "", raw)
    queries = [re.sub(r"^[\s\-\*\d\.\)]+", "", line).strip() for line in raw.splitlines()]
    queries = [q for q in queries if len(q) > 8][:8]

    if use_cache:
        cache[key] = {
            "backend": backend,
            "model": used_model,
            "scenario": scenario[:60],
            "queries": queries,
        }
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return queries


def multi_query_search(retriever, queries: list[str], top_k: int) -> list[dict[str, Any]]:
    """Round-robin merge: take each query's #1 hit, then each query's #2, ... until top_k.

    Round-robin (rather than pooling all scores) keeps one verbose query from
    taking every slot, so each compliance question gets represented.
    """
    rankings = [retriever.search(q, top_k=top_k, split_subqueries=False) for q in queries]
    merged: dict[str, dict[str, Any]] = {}
    for depth in range(top_k):
        for ranking in rankings:
            if len(merged) >= top_k:
                return list(merged.values())
            if depth < len(ranking):
                merged.setdefault(ranking[depth]["chunk_id"], ranking[depth])
    return list(merged.values())
