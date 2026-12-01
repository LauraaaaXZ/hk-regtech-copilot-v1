"""Section routing: let the LLM pick guideline sections from their headings.

Why: keyword retrieval misses paragraphs whose wording shares nothing with the
scenario. Case 4 says "refuses to provide the share register"; the rule (SFC AML
Guideline 4.17) is headed "Failure to satisfactorily complete CDD measures". An LLM
reading the heading list bridges that meaning gap; BM25 cannot.

Scope: only documents whose chunks carry a section heading (`chunk["context"]`,
produced by ingest.chunk_guideline_pdf), filtered to the firm's regulator.
Circulars without section headings are not covered.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_PATH = BASE_DIR / "data" / "eval" / "section_cache.json"
MAX_SECTIONS = 6

PROMPT = """You are a Hong Kong financial compliance officer screening a business scenario.
Below is a list of section headings from regulatory guidelines. Pick the sections
(at most {n}) whose rules you would need to check for this scenario, most important
first. Include sections that cover facts the scenario mentions AND what the firm must
do when a requirement cannot be met. If none is relevant, return [].

Return ONLY a JSON array of section keys exactly as written before the "|",
e.g. ["SFC-AML-2023 4.3", "SFC-AML-2023 4.17"].

Scenario:
{scenario}

Section headings:
{catalog}"""


def section_key(chunk: dict[str, Any]) -> str | None:
    ctx = chunk.get("context") or ""
    return f"{chunk['doc_id']} {ctx.split()[0]}" if ctx else None


def catalog(chunks: list[dict[str, Any]], allowed_regulators: set[str] | None) -> dict[str, str]:
    """{section key: heading text} for documents with headings, in document order."""
    out: dict[str, str] = {}
    for c in chunks:
        key = section_key(c)
        if key and key not in out and (not allowed_regulators or c["regulator"] in allowed_regulators):
            title = re.sub(r"\s+", " ", c["context"].split(" ", 1)[1] if " " in c["context"] else "")
            out[key] = title[:90]
    return out


def pick_sections(scenario: str, cat: dict[str, str], use_cache: bool = True) -> dict[str, Any]:
    """Ask the gateway LLM which sections apply. Cached by (scenario, catalog keys)."""
    key = hashlib.sha256(("v1\n" + scenario + "\n" + "|".join(cat)).encode("utf-8")).hexdigest()[:16]
    cache: dict[str, Any] = {}
    if use_cache and CACHE_PATH.exists():
        cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        if key in cache:
            return cache[key]

    from analyzer import call_hkubs_gateway

    lines = "\n".join(f"{k} | {t}" for k, t in cat.items())
    raw, model = call_hkubs_gateway(
        "You select relevant regulatory sections. Output only JSON.",
        PROMPT.format(n=MAX_SECTIONS, scenario=scenario, catalog=lines),
        max_tokens=400,
    )
    m = re.search(r"\[.*\]", raw, re.S)
    try:
        returned = [str(x).strip() for x in json.loads(m.group(0))] if m else []
    except json.JSONDecodeError:
        returned = []
    picked = [k for k in returned if k in cat][:MAX_SECTIONS]
    result = {"sections": picked, "invented": [k for k in returned if k not in cat], "model": model}
    if use_cache:
        cache[key] = result
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def section_candidates(
    retriever,
    queries: list[str],
    sections: list[str],
    weights: dict[str, float] | None,
    per_section: int = 3,
) -> list[list[dict[str, Any]]]:
    """For each chosen section, its chunks ranked by RRF over the rewritten queries."""
    fused: dict[str, float] = {}
    for q in queries:
        ranking = retriever.search(q, top_k=len(retriever.chunks), split_subqueries=False, regulator_weights=weights)
        for rank, c in enumerate(ranking, start=1):
            fused[c["chunk_id"]] = fused.get(c["chunk_id"], 0.0) + 1.0 / (60 + rank)
    out = []
    for sec in sections:
        members = [c for c in retriever.chunks if section_key(c) == sec]
        members.sort(key=lambda c: fused.get(c["chunk_id"], 0.0), reverse=True)
        out.append(members[:per_section])
    return out
