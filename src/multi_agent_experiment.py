"""EXPERIMENT: single-agent vs multi-agent report writing on identical evidence.

Retrieval is fixed (single-call 15 queries + whole-document expansion, the best
strategy measured in eval_retrieval.py), so the only variable is HOW the report is
written:

  single : 1 call  - the existing system prompt writes the whole report
  multi  : 7 calls - scope reviewer -> 5 function teams -> chief compliance officer

Both reports are checked automatically for the two most dangerous errors:
  - fabricated citations  (cited location not in the evidence)
  - wrong-regulator citations (doc listed under wrong_regulator in the answer key)

Usage:
    python src/multi_agent_experiment.py --case 3          # reuses saved run if present
    python src/multi_agent_experiment.py --case 3 --fresh  # spend gateway calls again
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

from analyzer import call_hkubs_gateway, load_prompts  # noqa: E402
from eval_retrieval import covered, span_of_chunk  # noqa: E402
from perspectives import PERSPECTIVES, single_call_queries  # noqa: E402
from query_rewrite import multi_query_search  # noqa: E402
from retriever import BilingualBM25Retriever, expand_to_documents, format_chunks_for_prompt  # noqa: E402

OUT_DIR = BASE_DIR / "outputs"
GOLD_PATH = BASE_DIR / "data" / "eval" / "gold_answers.json"
CASES_PATH = BASE_DIR / "data" / "test_cases.json"

RULES = """Hard rules:
- Use ONLY the reference clauses provided. Never use regulations from memory.
- Every claim ends with its source as [Chunk ID]. No source, no claim.
- If the clauses do not cover something, write: [当前知识库未覆盖，需合规官人工复核]
Write in Chinese."""

SCOPE_PROMPT = """You are the regulatory-scope reviewer in a Hong Kong compliance department.
Answer two things, briefly:
1. What type of firm is this and which regulator(s) supervise it? If the scenario
   does not say, state the assumption and what would change if it were different.
2. For EACH document in the reference clauses (by doc_id prefix of the Chunk IDs),
   say APPLIES or DOES NOT APPLY to this firm, with a one-line reason based on who
   the document is addressed to.
{rules}

## Reference clauses
{evidence}

## Scenario
{scenario}"""

TEAM_PROMPT = """You are the {name} team of a Hong Kong compliance department.
Your remit is ONLY: {remit}.
The scope reviewer's note (follow it; do not cite documents it marks DOES NOT APPLY
as binding):
{scope}

List up to 5 findings in your remit: the requirement, why it matters for this
scenario, severity (高/中/低), and the source. Also list facts the business must
clarify for your remit. Stay inside your remit.
{rules}

## Reference clauses
{evidence}

## Scenario
{scenario}"""

CHIEF_PROMPT = """You are the Chief Compliance Officer. Merge the scope note and team
findings below into ONE report in the exact 4-section format of your system prompt.
- Drop any finding whose only source is a document the scope note marks DOES NOT APPLY.
- Remove duplicates; where teams conflict, say so and pick the stricter reading.
- Keep every citation exactly as the teams wrote it; add no new sources.

## Scope note
{scope}

## Team findings
{teams}

## Scenario
{scenario}"""


# The HKUBS gateway rejects prompts over 32,000 characters. Keep evidence under a
# budget that leaves room for instructions, the scenario and (for the chief) team notes.
EVIDENCE_BUDGET = 24_000


def retrieve(scenario: str, k: int = 6, budget: int = EVIDENCE_BUDGET) -> list[dict]:
    r = BilingualBM25Retriever.from_disk()
    ranked = expand_to_documents(multi_query_search(r, single_call_queries(scenario), k), r.chunks)
    kept, used = [], 0
    for c in ranked:  # expanded documents come first, then the remaining hits
        if used + len(c["text"]) > budget:
            continue  # skip, but a smaller later chunk may still fit
        kept.append(c)
        used += len(c["text"])
    return kept


def run_single(scenario: str, evidence: str) -> tuple[str, int]:
    system_prompt, user_template = load_prompts()
    user = user_template.format(retrieved_chunks=evidence, business_scenario=scenario)
    report, _ = call_hkubs_gateway(system_prompt, user, max_tokens=3000)
    return report, 1


def run_multi(scenario: str, evidence: str) -> tuple[str, int, dict]:
    sys_role = "You are a precise Hong Kong financial compliance analyst."
    scope, _ = call_hkubs_gateway(
        sys_role, SCOPE_PROMPT.format(rules=RULES, evidence=evidence, scenario=scenario), max_tokens=1200
    )
    teams = {}
    for name, remit in PERSPECTIVES.items():
        teams[name], _ = call_hkubs_gateway(
            sys_role,
            TEAM_PROMPT.format(name=name, remit=remit, scope=scope, rules=RULES, evidence=evidence, scenario=scenario),
            max_tokens=1500,
        )
    system_prompt, _ = load_prompts()
    team_text = "\n\n".join(f"### {n}\n{t}" for n, t in teams.items())
    report, _ = call_hkubs_gateway(
        system_prompt, CHIEF_PROMPT.format(scope=scope, teams=team_text, scenario=scenario), max_tokens=3000
    )
    return report, 2 + len(teams), {"scope": scope, "teams": teams}


CITE_RE = re.compile(
    r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+#"
    r"(?:para[\d.]+(?:-[\d.]+)?(?:_part\d+)?|P\d+-C\d+|S\d+|footnotes)"
)


# "[SFC-24EC55#para26, 30]" or "#para14-15, 18": extra paragraphs after a comma belong
# to the same document. Without this, multi-paragraph citations were under-counted.
_CITE_LIST_RE = re.compile(
    r"([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)#para([\d.]+(?:-[\d.]+)?)(?:\([a-z]+\))?"
    r"((?:\s*[,，、]\s*[\d.]+(?:-[\d.]+)?(?:\([a-z]+\))?)+)"
)


def expand_citations(report: str) -> list[str]:
    """All cited chunk-style IDs, with comma-listed paragraphs expanded."""
    cited = CITE_RE.findall(report)
    for doc, _first, rest in _CITE_LIST_RE.findall(report):
        for extra in re.split(r"\s*[,，、]\s*", rest.strip(" ,，、")):
            extra = re.sub(r"\([a-z]+\)$", "", extra)  # "26(c)" -> "26"
            if extra:
                cited.append(f"{doc}#para{extra}")
    return cited


def cited_spans(report: str) -> list:
    return [s for s in (span_of_chunk(c) for c in expand_citations(report)) if s]


def check_citations(report: str, chunks: list[dict], wrong_docs: set[str]) -> dict:
    """A citation is valid if both ends of the range it names fall inside the evidence
    (the model may cite para15 of chunk para14-16)."""
    ev_ids = {c["chunk_id"] for c in chunks}
    ev_spans = [s for s in (span_of_chunk(c["chunk_id"]) for c in chunks) if s]
    cited = expand_citations(report)
    fabricated, wrong_reg = [], []
    for cid in cited:
        sp = span_of_chunk(cid)
        if sp:
            doc, kind, lo, hi = sp
            ok = covered((doc, kind, lo), ev_spans) and covered((doc, kind, hi), ev_spans)
        else:
            ok = cid in ev_ids
        if not ok:
            fabricated.append(cid)
        if cid.split("#")[0] in wrong_docs:
            wrong_reg.append(cid)
    return {
        "citations": len(cited),
        "unique": len(set(cited)),
        "fabricated": sorted(set(fabricated)),
        "wrong_regulator": sorted(set(wrong_reg)),
        "gaps_flagged": report.count("未覆盖"),
        "chars": len(report),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", type=int, default=3)
    ap.add_argument("--fresh", action="store_true", help="ignore saved run and call the gateway again")
    args = ap.parse_args()

    scenario = {c["id"]: c["scenario"] for c in json.loads(CASES_PATH.read_text(encoding="utf-8"))}[args.case]
    gold = {c["case_id"]: c for c in json.loads(GOLD_PATH.read_text(encoding="utf-8"))["cases"]}.get(args.case, {})
    wrong_docs = {w["doc_id"] for w in gold.get("wrong_regulator", [])}

    chunks = retrieve(scenario)
    evidence = format_chunks_for_prompt(chunks)
    saved = OUT_DIR / f"multi_agent_case{args.case}.json"

    if saved.exists() and not args.fresh:
        run = json.loads(saved.read_text(encoding="utf-8"))
        print(f"[reuse] {saved} (no gateway calls; pass --fresh to rerun)")
    else:
        single, n1 = run_single(scenario, evidence)
        multi, n2, trace = run_multi(scenario, evidence)
        run = {"single": single, "multi": multi, "calls": {"single": n1, "multi": n2}, "trace": trace}
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
        for name in ("single", "multi"):
            (OUT_DIR / f"multi_agent_case{args.case}_{name}.md").write_text(run[name], encoding="utf-8")
        print(f"[run] gateway calls: single={n1}, multi={n2}; saved {saved}")

    print(f"evidence: {len(chunks)} chunks, {sum(len(c['text']) for c in chunks):,} chars")
    for name in ("single", "multi"):
        r = check_citations(run[name], chunks, wrong_docs)
        print(
            f"{name:<6} calls={run['calls'][name]} | citations={r['citations']} (unique {r['unique']}) | "
            f"fabricated={r['fabricated'] or 0} | wrong-regulator={r['wrong_regulator'] or 0} | "
            f"'未覆盖' flags={r['gaps_flagged']} | {r['chars']:,} chars"
        )


if __name__ == "__main__":
    main()
