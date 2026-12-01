"""Fine stage of two-stage retrieval: an LLM re-ranks coarse candidates.

Coarse stage (cheap, maximise recall): routed BM25 + query rewrite + RRF, top ~30.
Fine stage (this file, maximise precision): the gateway LLM reads the scenario and a
short excerpt of each candidate and returns the IDs it would need, best first.

Design choices (see LEARNING_LOG):
- Excerpts are truncated to EXCERPT_CHARS so 30 candidates fit the gateway's 32k cap.
  Cost: a decisive sentence late in a chunk is invisible to the reranker.
- One call returns up to RETURN_N IDs, so k=6 and k=10 share a call (cached).
- IDs the model invents are dropped and counted; short answers are filled from the
  coarse order, so the fine stage can never return fewer chunks than asked.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_PATH = BASE_DIR / "data" / "eval" / "rerank_cache.json"
EXCERPT_CHARS = 700
RETURN_N = 15

RERANK_PROMPT = """You are a Hong Kong financial compliance officer screening a business scenario.
Below are {n} candidate regulatory passages. Choose the passages you would need to
write the compliance screening, and rank them, most necessary first.

Prefer passages that:
- state an obligation or prohibition ("must", "should", "must not") that this
  scenario triggers, or a definition that decides whether a rule applies;
- say whether the rules apply to this firm, what makes the case high-risk, what
  must happen before launch (approval, notification, consultation), and what the
  firm must do when facts are missing or a requirement cannot be met;
- come from the regulator that licenses this firm.
Skip background, history, examples of unrelated business, and contact details.

Return ONLY a JSON array of up to {ret} passage IDs, e.g. ["ID1", "ID2"].

Scenario:
{scenario}

Candidates:
{candidates}"""


def _excerpt(chunk: dict[str, Any], limit: int = EXCERPT_CHARS) -> str:
    text = re.sub(r"\s+", " ", chunk["text"]).strip()
    return text[:limit] + (" ..." if len(text) > limit else "")


def build_prompt(scenario: str, candidates: list[dict[str, Any]], excerpt_chars: int = EXCERPT_CHARS) -> str:
    blocks = [
        f"[{c['chunk_id']}] ({c['regulator']} | {c['doc_name'][:70]} | {c['section_or_page']})\n"
        f"{_excerpt(c, excerpt_chars)}"
        for c in candidates
    ]
    return RERANK_PROMPT.format(
        n=len(candidates), ret=RETURN_N, scenario=scenario, candidates="\n\n".join(blocks)
    )


def llm_rank_ids(
    scenario: str,
    candidates: list[dict[str, Any]],
    use_cache: bool = True,
    excerpt_chars: int = EXCERPT_CHARS,
) -> dict[str, Any]:
    """Return {"ids": [...ranked valid ids], "invented": [...], "model": ...}; cached."""
    cand_ids = [c["chunk_id"] for c in candidates]
    tag = "v1" if excerpt_chars == EXCERPT_CHARS else f"v1|x{excerpt_chars}"
    key = hashlib.sha256((tag + "\n" + scenario + "\n" + "|".join(cand_ids)).encode("utf-8")).hexdigest()[:16]
    cache: dict[str, Any] = {}
    if use_cache and CACHE_PATH.exists():
        cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        if key in cache:
            return cache[key]

    from analyzer import call_hkubs_gateway

    raw, model = call_hkubs_gateway(
        "You rank regulatory passages. Output only JSON.",
        build_prompt(scenario, candidates, excerpt_chars),
        max_tokens=800,
    )
    m = re.search(r"\[.*\]", raw, re.S)
    try:
        returned = json.loads(m.group(0)) if m else []
    except json.JSONDecodeError:
        returned = re.findall(r"[A-Z][A-Z0-9-]+#[\w.\-]+", raw)
    valid = set(cand_ids)
    ids, invented = [], []
    for rid in returned:
        rid = str(rid).strip().strip("[]")
        if rid in valid and rid not in ids:
            ids.append(rid)
        elif rid not in valid:
            invented.append(rid)
    result = {"ids": ids, "invented": invented, "model": model, "scenario": scenario[:40]}
    if use_cache:
        cache[key] = result
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def rerank(
    scenario: str,
    candidates: list[dict[str, Any]],
    top_k: int,
    excerpt_chars: int = EXCERPT_CHARS,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """LLM order first, then fill from coarse order. Returns (chunks, info)."""
    res = llm_rank_ids(scenario, candidates, excerpt_chars=excerpt_chars)
    by_id = {c["chunk_id"]: c for c in candidates}
    order = res["ids"] + [cid for cid in by_id if cid not in res["ids"]]
    info = {"llm_picked": len(res["ids"]), "invented_ids": res["invented"], "rerank_model": res["model"]}
    return [by_id[cid] for cid in order[:top_k]], info
