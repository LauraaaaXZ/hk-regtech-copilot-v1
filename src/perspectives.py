"""Multi-perspective query generation (experiment).

Idea: a compliance department is several functions, each asking different questions.
Each perspective is a separate LLM call that only thinks about its own function, so
issues the business never mentioned (approvals, tech, data) are less likely to be
crowded out.

Control: `single_call_queries(n=15)` asks ONE call for the same number of queries,
so a win for perspectives can't be explained by "more queries" alone.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_PATH = BASE_DIR / "data" / "eval" / "perspective_cache.json"

# Generic compliance functions, not tuned to any test case.
PERSPECTIVES = {
    "licensing": "licensing, product authorisation, regulator approval, consultation and notification duties",
    "investor_protection": "investor eligibility (professional vs retail), suitability, selling practices and disclosure to clients",
    "tech_ops": "technology, model and operational risk: validation, testing, third-party providers, cybersecurity, resilience",
    "data_privacy": "personal data privacy, confidential client information, data sent to external systems",
    "aml_kyc": "anti-money laundering, customer due diligence and KYC",
}

PERSPECTIVE_PROMPT = """You work in the {name} team of a Hong Kong financial institution's
compliance department. Your remit is ONLY: {remit}.

Read the business scenario. Write {n} short English search queries for Hong Kong
regulatory requirements (SFC / HKMA) that YOUR team would need to check, including
issues the business did not mention. If your remit is barely relevant, still write
the {n} most relevant queries.

Output only the queries, one per line, no numbering.

Scenario:
{scenario}"""

SINGLE_PROMPT = """You are a Hong Kong financial compliance officer (SFC / HKMA).
Read the business scenario and write {n} short English search queries for the
regulatory requirements a compliance officer would need to check.

Cover the business's explicit plans AND issues it did not mention, across:
{remits}.

Output only the queries, one per line, no numbering.

Scenario:
{scenario}"""


def _ask(prompt: str, n: int) -> tuple[list[str], str]:
    from analyzer import call_hkubs_gateway

    raw, model = call_hkubs_gateway(
        "You write concise regulatory search queries.", prompt, max_tokens=512
    )
    raw = re.sub(r"(?s)<think>.*?</think>", "", raw)
    lines = [re.sub(r"^[\s\-\*\d\.\)]+", "", ln).strip() for ln in raw.splitlines()]
    return [q for q in lines if len(q) > 8][:n], model


def _cached(key_text: str, make):
    """Cache LLM outputs so reruns are free and reproducible."""
    key = hashlib.sha256(key_text.encode("utf-8")).hexdigest()[:16]
    cache = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {}
    if key not in cache:
        queries, model = make()
        cache[key] = {"model": model, "label": key_text.split("\n")[0], "queries": queries}
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return cache[key]["queries"]


def perspective_queries(scenario: str, n_per: int = 3) -> list[list[str]]:
    """One LLM call per perspective; returns a list of query lists (one per team)."""
    out = []
    for name, remit in PERSPECTIVES.items():
        prompt = PERSPECTIVE_PROMPT.format(name=name, remit=remit, n=n_per, scenario=scenario)
        out.append(_cached(f"perspective:{name}:{n_per}\n{scenario}", lambda p=prompt: _ask(p, n_per)))
    return out


def single_call_queries(scenario: str, n: int = 15) -> list[str]:
    """Control: one call, same remits, same total number of queries."""
    prompt = SINGLE_PROMPT.format(n=n, remits="; ".join(PERSPECTIVES.values()), scenario=scenario)
    return _cached(f"single:{n}\n{scenario}", lambda: _ask(prompt, n))


def interleave(groups: list[list[str]]) -> list[str]:
    """Order queries team1-q1, team2-q1, ..., team1-q2, ... so round-robin retrieval
    gives every team its best query before any team gets a second one."""
    out = []
    for i in range(max(map(len, groups), default=0)):
        out += [g[i] for g in groups if i < len(g)]
    return out
