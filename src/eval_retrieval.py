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

from retriever import BilingualBM25Retriever  # noqa: E402

GOLD_PATH = BASE_DIR / "data" / "eval" / "gold_answers.json"
CASES_PATH = BASE_DIR / "data" / "test_cases.json"


# --- Step 1: translate a chunk ID into the official locations it contains ---------
# The answer key speaks in (doc, paragraph) / (doc, page); the retriever returns chunk
# IDs. This function is the bridge, so re-chunking never invalidates the answer key.
def locations_in_chunk(chunk_id: str) -> set[tuple[str, str, int]]:
    doc_id, _, part = chunk_id.partition("#")
    m = re.fullmatch(r"para(\d+)(?:-(\d+))?", part)  # e.g. para19-23
    if m:
        first = int(m.group(1))
        last = int(m.group(2) or first)
        return {(doc_id, "para", n) for n in range(first, last + 1)}
    m = re.fullmatch(r"P(\d+)-C\d+", part)  # e.g. P3-C1 = page 3
    if m:
        return {(doc_id, "page", int(m.group(1)))}
    return set()  # footnotes, markdown sections: not addressable in the answer key


# --- Step 2: list the locations one answer-key item asks for ----------------------
def locations_in_item(item: dict) -> set[tuple[str, str, int]]:
    kind = "para" if "paras" in item else "page"
    return {(item["doc_id"], kind, n) for n in item.get("paras", item.get("pages", []))}


# --- Step 3: score one case at one k ----------------------------------------------
def score(retriever, scenario: str, gold_case: dict, k: int) -> dict:
    retrieved: set[tuple[str, str, int]] = set()
    for chunk in retriever.search(scenario, top_k=k):
        retrieved |= locations_in_chunk(chunk["chunk_id"])

    must_items = gold_case["must"]
    need = set().union(*(locations_in_item(it) for it in must_items))
    # Item-level: a red line counts as found if ANY of its paragraphs was retrieved,
    # because one paragraph is enough for the model to raise the issue.
    missed = [it for it in must_items if not (locations_in_item(it) & retrieved)]
    return {
        "para_recall": (len(need & retrieved), len(need)),
        "item_recall": (len(must_items) - len(missed), len(must_items)),
        "missed": missed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrieval recall@k against the answer key")
    parser.add_argument("--k", type=int, nargs="+", default=[4, 6, 10])
    args = parser.parse_args()

    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    scenarios = {c["id"]: c["scenario"] for c in json.loads(CASES_PATH.read_text(encoding="utf-8"))}
    retriever = BilingualBM25Retriever.from_disk()

    for case in gold["cases"]:
        print(f"\n=== Case {case['case_id']}  (must items: {len(case['must'])}) ===")
        print(f"{'k':>4} | {'must items':>10} | {'must paras':>10} | missed items")
        for k in args.k:
            r = score(retriever, scenarios[case["case_id"]], case, k)
            ih, it = r["item_recall"]
            ph, pt = r["para_recall"]
            missed = "; ".join(f"{m['doc_id']} {m.get('paras', m.get('pages'))}" for m in r["missed"])
            print(f"{k:>4} | {ih:>4}/{it:<5} | {ph:>4}/{pt:<5} | {missed or '-'}")


if __name__ == "__main__":
    main()
