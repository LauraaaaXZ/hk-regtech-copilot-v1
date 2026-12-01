"""Measure retrieval recall@k against the paragraph-level answer key.

Usage:
    python src/eval_retrieval.py            # all cases in the answer key, k = 4 6 10
    python src/eval_retrieval.py --k 6 15   # custom k values
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
BASE_DIR = SRC_DIR.parent
sys.path.insert(0, str(SRC_DIR))

from perspectives import interleave, perspective_queries, single_call_queries  # noqa: E402
from query_rewrite import generate_queries, multi_query_search  # noqa: E402
from retriever import BilingualBM25Retriever, expand_to_documents  # noqa: E402
from routing import detect_firm_regulator, regulator_weights  # noqa: E402

GOLD_PATH = BASE_DIR / "data" / "eval" / "gold_answers.json"
CASES_PATH = BASE_DIR / "data" / "test_cases.json"


# --- Step 1: translate a chunk ID into the official locations it contains ---------
# The answer key speaks in (doc, paragraph) / (doc, page); the retriever returns chunk
# IDs. This function is the bridge, so re-chunking never invalidates the answer key.
#
# A location is (doc_id, kind, key) where key is a tuple so "4.10.3" -> (4, 10, 3) and
# plain "19" -> (19,). Chunks cover a *range* of keys: "para4.10.3-4.10.6" can't be
# enumerated (we don't know which IDs exist in between), but tuple comparison tells us
# whether "4.10.4" falls inside it.
Span = tuple[str, str, tuple[int, ...], tuple[int, ...]]  # (doc, kind, lo, hi)
Loc = tuple[str, str, tuple[int, ...]]  # (doc, kind, key)


def para_key(pid) -> tuple[int, ...]:
    return tuple(int(x) for x in str(pid).split("."))


def span_of_chunk(chunk_id: str) -> Span | None:
    doc_id, _, part = chunk_id.partition("#")
    part = re.sub(r"_part\d+$", "", part)  # a split paragraph keeps its official ID
    m = re.fullmatch(r"para([\d.]+)(?:-([\d.]+))?", part)  # para19-23, para4.10.3-4.10.6
    if m:
        lo = para_key(m.group(1))
        return (doc_id, "para", lo, para_key(m.group(2)) if m.group(2) else lo)
    m = re.fullmatch(r"P(\d+)-C\d+", part)  # e.g. P3-C1 = page 3
    if m:
        page = (int(m.group(1)),)
        return (doc_id, "page", page, page)
    return None  # footnotes, markdown sections: not addressable in the answer key


def covered(loc: Loc, spans: list[Span]) -> bool:
    doc, kind, key = loc
    return any(d == doc and k == kind and lo <= key <= hi for d, k, lo, hi in spans)


# --- Step 2: list the locations one answer-key item asks for ----------------------
def locations_in_item(item: dict) -> set[Loc]:
    kind = "para" if "paras" in item else "page"
    return {(item["doc_id"], kind, para_key(n)) for n in item.get("paras", item.get("pages", []))}


# --- Strategies: each returns the chunks that would be sent to the model -----------
def strat_baseline(retriever, scenario: str, k: int) -> list[dict]:
    return retriever.search(scenario, top_k=k)


def strat_expand_docs(retriever, scenario: str, k: int) -> list[dict]:
    return expand_to_documents(retriever.search(scenario, top_k=k), retriever.chunks)


def strat_rewrite(retriever, scenario: str, k: int) -> list[dict]:
    return multi_query_search(retriever, generate_queries(scenario), k)


def strat_rewrite_expand(retriever, scenario: str, k: int) -> list[dict]:
    return expand_to_documents(strat_rewrite(retriever, scenario, k), retriever.chunks)


def strat_perspectives(retriever, scenario: str, k: int) -> list[dict]:
    return multi_query_search(retriever, interleave(perspective_queries(scenario)), k)


def strat_perspectives_expand(retriever, scenario: str, k: int) -> list[dict]:
    return expand_to_documents(strat_perspectives(retriever, scenario, k), retriever.chunks)


def strat_single15(retriever, scenario: str, k: int) -> list[dict]:
    return multi_query_search(retriever, single_call_queries(scenario), k)


def strat_single15_expand(retriever, scenario: str, k: int) -> list[dict]:
    return expand_to_documents(strat_single15(retriever, scenario, k), retriever.chunks)


def strat_rw_typed(retriever, scenario: str, k: int) -> list[dict]:
    return multi_query_search(retriever, generate_queries(scenario, version="v2_typed"), k)


def strat_rw_free(retriever, scenario: str, k: int) -> list[dict]:
    return multi_query_search(retriever, generate_queries(scenario, version="v2_free"), k)


def make_routed(version: str, mode: str, merge: str = "round_robin"):
    """B: rewrite prompt `version` + regulator routing `mode` (hard / soft); C: `merge`."""

    def strat(retriever, scenario: str, k: int) -> list[dict]:
        weights = regulator_weights(detect_firm_regulator(scenario), mode)
        queries = generate_queries(scenario, version=version)
        return multi_query_search(retriever, queries, k, weights, merge=merge)

    return strat


_VERSIONS = (("v1", "v1"), ("typed", "v2_typed"), ("free", "v2_free"))
ROUTED = {
    f"{short}+{mode}": make_routed(version, mode)
    for short, version in _VERSIONS
    for mode in ("hard", "soft")
}
ROUTED.update({f"{short}+soft+rrf": make_routed(version, "soft", "rrf") for short, version in _VERSIONS})


def strat_rerank(retriever, scenario: str, k: int) -> list[dict]:
    """Two-stage: coarse top-30 (v1 + soft routing + RRF), LLM rerank, keep k."""
    from rerank import rerank

    candidates = make_routed("v1", "soft", "rrf")(retriever, scenario, 30)
    return rerank(scenario, candidates, k)[0]


STRATEGIES = {
    "rerank": strat_rerank,
    **ROUTED,
    "rw_typed": strat_rw_typed,  # A1: classify scenario type, then type checklist
    "rw_free": strat_rw_free,  # A2: no checklist (control)
    "persp": strat_perspectives,  # multi-perspective (5 calls)
    "persp+expand": strat_perspectives_expand,
    "single15": strat_single15,  # control: 1 call, same query count
    "single15+expand": strat_single15_expand,
    "baseline": strat_baseline,
    "expand_docs": strat_expand_docs,  # approach 1
    "rewrite": strat_rewrite,  # approach 2
    "rewrite+expand": strat_rewrite_expand,  # approach 3
}


# --- Step 3: score one set of retrieved chunks ------------------------------------
def score(chunks: list[dict], gold_case: dict) -> dict:
    spans = [s for s in (span_of_chunk(c["chunk_id"]) for c in chunks) if s]

    must_items = gold_case["must"]
    need = set().union(*(locations_in_item(it) for it in must_items))
    # Item-level: a red line counts as found if ANY of its paragraphs was retrieved,
    # because one paragraph is enough for the model to raise the issue.
    missed = [
        it for it in must_items if not any(covered(loc, spans) for loc in locations_in_item(it))
    ]
    return {
        "para_recall": (sum(covered(loc, spans) for loc in need), len(need)),
        "item_recall": (len(must_items) - len(missed), len(must_items)),
        "missed": missed,
        # Cost side of the tradeoff: how much text the model has to read.
        "prompt_chars": sum(len(c["text"]) for c in chunks),
        # Noise: chunks from a regulator that doesn't supervise this firm. Not an error
        # by itself, but it invites the model to cite the wrong rules.
        "wrong_reg": sum(
            c["doc_id"] in {w["doc_id"] for w in gold_case.get("wrong_regulator", [])}
            for c in chunks
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrieval recall@k against the answer key")
    parser.add_argument("--k", type=int, nargs="+", default=[4, 6, 10])
    parser.add_argument("--strategy", nargs="+", default=list(STRATEGIES), choices=list(STRATEGIES))
    args = parser.parse_args()

    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    scenarios = {c["id"]: c["scenario"] for c in json.loads(CASES_PATH.read_text(encoding="utf-8"))}
    retriever = BilingualBM25Retriever.from_disk()

    for case in gold["cases"]:
        print(f"\n=== Case {case['case_id']}  (must items: {len(case['must'])}) ===")
        print(
            f"{'strategy':<14} {'k':>3} | {'must items':>10} | {'must paras':>10} | "
            f"{'prompt chars':>12} | {'wrong-reg':>9} | missed items"
        )
        for name in args.strategy:
            for k in args.k:
                chunks = STRATEGIES[name](retriever, scenarios[case["case_id"]], k)
                r = score(chunks, case)
                ih, it = r["item_recall"]
                ph, pt = r["para_recall"]
                missed = "; ".join(f"{m['doc_id']} {m.get('paras', m.get('pages'))}" for m in r["missed"])
                print(
                    f"{name:<14} {k:>3} | {ih:>4}/{it:<5} | {ph:>4}/{pt:<5} | "
                    f"{r['prompt_chars']:>12,} | {r['wrong_reg']:>9} | {missed or '-'}"
                )


if __name__ == "__main__":
    main()
