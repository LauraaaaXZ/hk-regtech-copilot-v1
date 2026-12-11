"""Offline regression test: lock the README retrieval numbers (k=10, must-items).

Runs entirely from data/eval/*_cache.json. A placeholder key makes any cache miss fail
loudly instead of spending gateway quota; the hash check proves no cache was rewritten.
Run: python -m pytest tests -q   (or: python tests/test_eval_regression.py)
"""
import hashlib, json, os, sys
from pathlib import Path

os.environ["HKU_GATEWAY_API_KEY"] = "hku_live_your_key_here"  # never call the real gateway
BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "src"))
from eval_retrieval import STRATEGIES, score  # noqa: E402
from retriever import BilingualBM25Retriever  # noqa: E402

TUNED, HOLDOUT = {1, 3, 4}, {5, 6}


def must_hits(strategy: str) -> dict[int, int]:
    gold = json.loads((BASE / "data/eval/gold_answers.json").read_text(encoding="utf-8"))
    cases = {c["id"]: c["scenario"] for c in json.loads((BASE / "data/test_cases.json").read_text(encoding="utf-8"))}
    r = BilingualBM25Retriever.from_disk()
    return {g["case_id"]: score(STRATEGIES[strategy](r, cases[g["case_id"]], 10), g)["item_recall"][0] for g in gold["cases"]}


def test_readme_numbers_and_caches_untouched():
    caches = sorted((BASE / "data/eval").glob("*_cache.json"))
    before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in caches]
    default, baseline = must_hits("hroute_add+rerank"), must_hits("baseline")
    assert sum(default[c] for c in TUNED) == 18 and sum(default[c] for c in HOLDOUT) == 4, default
    assert sum(baseline[c] for c in TUNED) == 2 and sum(baseline[c] for c in HOLDOUT) == 0, baseline
    assert before == [hashlib.sha256(p.read_bytes()).hexdigest() for p in caches], "a cache file changed"


if __name__ == "__main__":
    test_readme_numbers_and_caches_untouched()
    print("OK: tuned 18/21, holdout 4/9, baseline 2/21 and 0/9; caches unchanged")
