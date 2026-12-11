"""Zero-dependency CLI runner for HK RegTech Copilot V1."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
BASE_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from analyzer import analyze_scenario  # noqa: E402

TEST_CASES_PATH = BASE_DIR / "data" / "test_cases.json"
OUTPUTS_DIR = BASE_DIR / "outputs"


def load_test_cases() -> list[dict]:
    return json.loads(TEST_CASES_PATH.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="HK RegTech Copilot V1 CLI Demo")
    parser.add_argument("--case", type=int, default=1, help="Preset test case ID (1-6; case 2 runs on an AI-written summary, not official text)")
    parser.add_argument("--query", type=str, default="", help="Custom business scenario text")
    parser.add_argument(
        "--mode",
        type=str,
        default="dry_run",
        choices=["dry_run", "hkubs_gateway", "ollama", "openai_compat"],
        help="Execution mode (default: dry_run; use hkubs_gateway for HKUBS MSc GenAI Gateway)",
    )
    parser.add_argument(
        "--model",
        type=str,
        default="",
        help="Model name (leave blank in hkubs_gateway to auto-pick from available_models())",
    )
    parser.add_argument("--top-k", type=int, default=10, help="Number of regulatory chunks to retrieve")
    parser.add_argument(
        "--retrieval",
        type=str,
        default="routed_sections_rerank",
        choices=["routed", "routed_rerank", "routed_sections_rerank", "baseline"],
        help=(
            "routed: regulator routing + LLM query rewrite + RRF; "
            "routed_rerank: routed top-30 then LLM rerank, +1 gateway call; "
            "routed_sections_rerank: + LLM picks guideline sections from headings, +1 more call (default); "
            "baseline: single-query BM25"
        ),
    )
    args = parser.parse_args()

    if args.query.strip():
        scenario = args.query.strip()
        label = "custom"
    else:
        cases = {c["id"]: c for c in load_test_cases()}
        if args.case not in cases:
            raise SystemExit(f"Invalid --case {args.case}. Available: {sorted(cases.keys())}")
        scenario = cases[args.case]["scenario"]
        label = f"case{args.case}"

    result = analyze_scenario(
        scenario=scenario,
        top_k=args.top_k,
        mode=args.mode,
        model=args.model,
        retrieval=args.retrieval,
    )

    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = OUTPUTS_DIR / f"report_{label}_{args.mode}_{ts}.md"
    out_path.write_text(result["report_markdown"], encoding="utf-8")

    info = result["retrieval_info"]
    print(f"[OK] Mode={args.mode} | Hits={len(result['retrieved_chunks'])} | Saved={out_path}")
    print(
        f"     Retrieval={info['strategy']} | Firm regulator={info['firm_regulator']} | "
        f"Prompt chars={info['prompt_chars']:,} | Dropped for size={info['dropped_for_budget']}"
    )
    if info.get("fallback_reason"):
        print(f"     WARNING fallback: {info['fallback_reason']}")
    cc = result.get("citation_check")
    if cc:
        print(
            f"     Citations={cc['citations']} (unique {cc['unique']}) | "
            f"Not in evidence={len(cc['fabricated'])} | Other-regulator={len(cc['wrong_regulator'])}"
        )
    print("-" * 72)
    for c in result["retrieved_chunks"]:
        print(f"  - [{c['chunk_id']}] ({c['regulator']}, score={c.get('score', '-')}) {c['section_or_page']}")


if __name__ == "__main__":
    main()
