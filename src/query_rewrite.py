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


# v2_typed: classify the scenario first, then use the checklist for that type only.
# v1's single checklist was product-oriented and produced off-topic queries on a KYC
# onboarding case. Caveat: the onboarding checklist names standard CDD topics that
# overlap the case 4 answer key, so its score is optimistic (v2_free is the control).
REWRITE_PROMPT_TYPED = """You are a Hong Kong financial compliance officer (SFC / HKMA).

Step 1. Classify the scenario into one or more of these types:
- PRODUCT: issuing, structuring or distributing an investment product
- ONBOARDING: opening an account / establishing a client relationship (KYC, AML/CFT)
- AI_TECH: using AI or other technology in regulated activities
- CROSS_BORDER: moving capital between Mainland China / Hong Kong / overseas

Step 2. Write 6-8 short English search queries, only for the types you chose, using
these areas as a guide:
- PRODUCT: product classification and complexity; who may invest (professional vs
  retail); authorisation and prior regulator consultation; technology and custody;
  disclosure in offering documents; who may distribute
- ONBOARDING: customer due diligence and beneficial ownership; politically exposed
  persons; higher-risk jurisdictions and enhanced due diligence; source of funds and
  third-party payments; incomplete due diligence and suspicious transaction reporting
- AI_TECH: governance and senior management; model validation and testing; human
  oversight; personal data and confidentiality; third-party providers; client disclosure
- CROSS_BORDER: outbound investment approvals; foreign exchange quotas; channels

Output the first line as "TYPES: <types>", then one query per line, no numbering.

Scenario:
{scenario}"""

# v2_free: no checklist at all. Control for the checklist's contribution.
REWRITE_PROMPT_FREE = """You are a Hong Kong financial compliance officer (SFC / HKMA).
Write 6-8 short English search queries to find the specific regulatory requirements
you would check for THIS scenario.

Rules:
- Each query must be tied to a concrete fact in the scenario, or to a fact the
  scenario conspicuously leaves out that decides the compliance outcome.
- Do not add generic topics that this scenario does not raise.
- Use the terminology of SFC / HKMA codes, guidelines and circulars.

Output only the queries, one per line, no numbering, no explanations.

Scenario:
{scenario}"""

PROMPTS = {"v1": REWRITE_PROMPT, "v2_typed": REWRITE_PROMPT_TYPED, "v2_free": REWRITE_PROMPT_FREE}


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
    version: str = "v1",
) -> list[str]:
    """Return compliance search queries for the scenario, cached by (version, backend, model, scenario).

    Caching makes evals reproducible and avoids spending gateway quota on reruns.
    """
    tag = "" if version == "v1" else f"{version}|"  # keeps existing v1 cache keys valid
    key = hashlib.sha256(f"{tag}{backend}:{model}\n{scenario}".encode("utf-8")).hexdigest()[:16]
    cache: dict[str, Any] = {}
    if use_cache and CACHE_PATH.exists():
        cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        if key in cache:
            return cache[key]["queries"]

    prompt = PROMPTS[version].format(scenario=scenario)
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
    lines = raw.splitlines()
    types = next((ln.split(":", 1)[1].strip() for ln in lines if ln.strip().upper().startswith("TYPES:")), "")
    lines = [ln for ln in lines if not ln.strip().upper().startswith("TYPES:")]
    queries = [re.sub(r"^[\s\-\*\d\.\)]+", "", line).strip().strip('"') for line in lines]
    queries = [q for q in queries if len(q) > 8][:8]

    if use_cache:
        cache[key] = {
            "version": version,
            "types": types,
            "backend": backend,
            "model": used_model,
            "scenario": scenario[:60],
            "queries": queries,
        }
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return queries


def multi_query_search(
    retriever,
    queries: list[str],
    top_k: int,
    regulator_weights: dict[str, float] | None = None,
    merge: str = "round_robin",
    depth: int = 30,
) -> list[dict[str, Any]]:
    """Merge per-query rankings into one list of top_k chunks.

    round_robin: each query's #1, then each query's #2, ... Keeps one verbose query
    from taking every slot, but also guarantees off-topic queries a slot.
    rrf (reciprocal rank fusion): score = sum over queries of 1 / (60 + rank).
    Chunks found by several queries rise; a chunk ranked high by one query still
    counts. 60 is the constant from the original RRF paper (Cormack et al. 2009).
    """
    n = max(top_k, depth) if merge == "rrf" else top_k
    rankings = [
        retriever.search(q, top_k=n, split_subqueries=False, regulator_weights=regulator_weights)
        for q in queries
    ]
    if merge == "rrf":
        fused: dict[str, float] = {}
        by_id: dict[str, dict[str, Any]] = {}
        for ranking in rankings:
            for rank, chunk in enumerate(ranking, start=1):
                fused[chunk["chunk_id"]] = fused.get(chunk["chunk_id"], 0.0) + 1.0 / (60 + rank)
                by_id.setdefault(chunk["chunk_id"], chunk)
        order = sorted(fused, key=fused.get, reverse=True)[:top_k]
        return [by_id[cid] for cid in order]
    merged: dict[str, dict[str, Any]] = {}
    for depth in range(top_k):
        for ranking in rankings:
            if len(merged) >= top_k:
                return list(merged.values())
            if depth < len(ranking):
                merged.setdefault(ranking[depth]["chunk_id"], ranking[depth])
    return list(merged.values())
