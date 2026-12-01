"""EXPERIMENT: compare report-writing models on identical, UNtruncated evidence.

Backend: any OpenAI-compatible endpoint from .env (OPENAI_BASE_URL / OPENAI_API_KEY),
here GetRun. Evidence = single-call 15 queries + whole-document expansion with no
character budget (the reason for leaving the 32k-char HKUBS gateway).

Results are saved per (case, model) under outputs/bakeoff/ and reused on rerun, so
gateway money is only spent once. Pass --fresh to call again.

Usage:
    python src/model_bakeoff.py --cases 1 3 --models deepseek-v4-flash kimi-k3
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

SRC_DIR = Path(__file__).resolve().parent
BASE_DIR = SRC_DIR.parent
sys.path.insert(0, str(SRC_DIR))

from analyzer import load_dotenv_if_present, load_prompts  # noqa: E402
from eval_retrieval import covered, locations_in_item  # noqa: E402
from multi_agent_experiment import check_citations, cited_spans, retrieve  # noqa: E402
from retriever import format_chunks_for_prompt  # noqa: E402

OUT_DIR = BASE_DIR / "outputs" / "bakeoff"
GOLD_PATH = BASE_DIR / "data" / "eval" / "gold_answers.json"
CASES_PATH = BASE_DIR / "data" / "test_cases.json"
DEFAULT_MODELS = ["deepseek-v4-flash", "kimi-k3", "glm-5.3-flash", "qwen3.8-flash"]


def call(model: str, system: str, user: str) -> dict:
    load_dotenv_if_present()
    base = os.environ["OPENAI_BASE_URL"].rstrip("/")
    t0 = time.time()
    # Streaming keeps bytes flowing while the model thinks for minutes; a silent
    # non-streamed request was being cut mid-way (SSL EOF), likely by a proxy.
    try:
        resp = requests.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
            json={
                "model": model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                # Reasoning models spend hidden tokens thinking before answering;
                # a small budget gives an empty or truncated report.
                "max_tokens": 12000,
                "stream": True,
                "stream_options": {"include_usage": True},
            },
            stream=True,
            timeout=(30, 300),  # (connect, max silence between streamed bytes)
        )
        if not resp.ok:
            return {"error": resp.text[:500], "seconds": round(time.time() - t0, 1)}
        parts, usage, finish = [], {}, None
        # Split on raw bytes, then decode: str.splitlines (used by decode_unicode=True)
        # also breaks on U+2028 etc., which models emit unescaped inside JSON strings.
        for raw in resp.iter_lines():
            line = raw.decode("utf-8")
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            ev = json.loads(payload)
            usage = ev.get("usage") or usage
            for ch in ev.get("choices", []):
                parts.append((ch.get("delta") or {}).get("content") or "")
                finish = ch.get("finish_reason") or finish
    except Exception as exc:  # one model failing must not lose the others' results
        return {"error": f"{type(exc).__name__}: {exc}"[:500], "seconds": round(time.time() - t0, 1)}
    return {
        "report": "".join(parts).strip(),
        "finish_reason": finish,
        "usage": usage,
        "seconds": round(time.time() - t0, 1),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", type=int, nargs="+", default=[1, 3])
    ap.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--sequential", action="store_true", help="one request at a time")
    args = ap.parse_args()

    scenarios = {c["id"]: c["scenario"] for c in json.loads(CASES_PATH.read_text(encoding="utf-8"))}
    gold = {c["case_id"]: c for c in json.loads(GOLD_PATH.read_text(encoding="utf-8"))["cases"]}
    system, user_tpl = load_prompts()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    for case_id in args.cases:
        chunks = retrieve(scenarios[case_id], budget=10**9)  # no truncation
        evidence = format_chunks_for_prompt(chunks)
        user = user_tpl.format(retrieved_chunks=evidence, business_scenario=scenarios[case_id])
        print(f"\n=== Case {case_id}: {len(chunks)} chunks, prompt {len(system) + len(user):,} chars ===")

        def run(model: str) -> tuple[str, dict]:
            path = OUT_DIR / f"case{case_id}_{model}.json"
            if path.exists() and not args.fresh:
                return model, json.loads(path.read_text(encoding="utf-8"))
            res = call(model, system, user)
            if "error" in res:  # don't cache failures, so a rerun retries them
                return model, res
            path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            if res.get("report"):
                path.with_suffix(".md").write_text(res["report"], encoding="utf-8")
            return model, res

        with ThreadPoolExecutor(max_workers=1 if args.sequential else len(args.models)) as pool:
            results = dict(pool.map(run, args.models))

        g = gold.get(case_id, {})
        wrong = {w["doc_id"] for w in g.get("wrong_regulator", [])}
        print(f"{'model':<18} {'must':>5} | {'fabricated':>10} | {'wrong-reg':>9} | {'未覆盖':>4} | "
              f"{'in/out/think tokens':>22} | {'sec':>5} | missing must items")
        for model in args.models:
            res = results[model]
            if "error" in res:
                print(f"{model:<18} ERROR {res['error'][:120]}")
                continue
            c = check_citations(res["report"], chunks, wrong)
            spans = cited_spans(res["report"])
            must = g.get("must", [])
            miss = [
                it.get("question", it["doc_id"])[:22]
                for it in must
                if not any(covered(loc, spans) for loc in locations_in_item(it))
            ]
            u = res["usage"]
            think = (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
            tok = f"{u.get('prompt_tokens', 0)}/{u.get('completion_tokens', 0)}/{think}"
            flag = "" if res.get("finish_reason") == "stop" else f" [finish={res.get('finish_reason')}]"
            print(f"{model:<18} {len(must) - len(miss):>2}/{len(must):<2} | {len(c['fabricated']):>10} | "
                  f"{len(c['wrong_regulator']):>9} | {c['gaps_flagged']:>4} | {tok:>22} | {res['seconds']:>5} | "
                  f"{'; '.join(miss) or '-'}{flag}")
            if c["fabricated"]:
                print(f"{'':<18}   fabricated: {c['fabricated']}")


if __name__ == "__main__":
    main()
