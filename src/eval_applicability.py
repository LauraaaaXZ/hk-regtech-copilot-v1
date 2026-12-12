"""Run the applicability guard over saved real reports in outputs/ (offline, no LLM).

Usage:  python src/eval_applicability.py

outputs/ is git-ignored, so this script only works on the machine that produced the
reports. Expected labels below were assigned by reading each report against the
official paragraphs (see MORNING_BRIEF_APPLICABILITY.md); reports not listed are
expected to raise no warning from R1-R4.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
BASE_DIR = SRC_DIR.parent
sys.path.insert(0, str(SRC_DIR))

from applicability_rules import check_applicability  # noqa: E402

EXPECTED = {
    # case 4: brother of a deputy minister treated as PEP, 4.11.7(b) never addressed
    "report_case4_hkubs_gateway_20261202_204703.md": {"R1_PEP_FAMILY"},
    # case 4 rerun after the prompt fix: conditional wording, but conditioned on the
    # brother's status, not on whether a sibling is a family member
    "report_case4_hkubs_gateway_20261202_213309.md": {"R1_PEP_FAMILY"},
    # case 5: 12.11.15 (ordering institution) applied to an incoming transfer;
    # "8,000 美元" where the source says "$8,000"
    "report_case5_hkubs_gateway_20261202_220249.md": {"R3_VA_ROLE", "R4_CURRENCY"},
}


def real_reports() -> list[Path]:
    out = BASE_DIR / "outputs"
    files = sorted(out.glob("report_case*_hkubs_gateway_*.md"))
    files += sorted(out.glob("multi_agent_case*_*.md")) + sorted((out / "bakeoff").glob("case*.md"))
    return files


def main() -> None:
    scenarios = {c["id"]: c["scenario"] for c in json.loads((BASE_DIR / "data/test_cases.json").read_text(encoding="utf-8"))}
    tp = fp = fn = 0
    for path in real_reports():
        case = int(re.search(r"case(\d+)", path.name).group(1))
        warnings = check_applicability(scenarios[case], path.read_text(encoding="utf-8"))
        fired = {w["rule"] for w in warnings}
        expected = EXPECTED.get(path.name, set())
        tp += len(fired & expected)
        fp += len(fired - expected)
        fn += len(expected - fired)
        mark = "OK " if fired == expected else "XX "
        print(f"{mark}{path.relative_to(BASE_DIR)} | expected {sorted(expected) or '-'} | fired {sorted(fired) or '-'}")
        for w in warnings:
            print(f"      {w['severity']:<6} {w['rule']}: {w['excerpt'][:110]}")
    print(f"\nRule-level: TP={tp} FP={fp} FN={fn} over {len(real_reports())} reports")


if __name__ == "__main__":
    main()
