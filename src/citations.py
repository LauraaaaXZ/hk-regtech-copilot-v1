"""Citation check: is every chunk ID the report cites actually in the evidence it was given?

Moved here from multi_agent_experiment.py so the report pipeline (analyzer.py) can use
it without importing an experiment script (which itself imports analyzer: a cycle).

What it catches: fabricated IDs and citations of the other regulator's documents.
What it cannot catch: a real paragraph applied to the wrong situation (applicability
errors, see LEARNING_LOG case 4 / case 5). That still needs a human reviewer.
"""

from __future__ import annotations

import re
from typing import Any

from eval_retrieval import covered, span_of_chunk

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
        # Strict count: the prompt's refusal marker only, not the "知识库未覆盖项" heading.
        "not_covered_flags": report.count("当前知识库未覆盖"),
        "chars": len(report),
    }


def format_check(check: dict[str, Any], firm_regulator: str | None) -> str:
    """Markdown block appended to a generated report."""
    other = {"SFC": "HKMA", "HKMA": "SFC"}.get(firm_regulator or "", "")
    lines = [
        "",
        "---",
        "### 引用核验（程序自动生成，非模型输出）",
        f"- 引用 {check['citations']} 处（去重 {check['unique']} 个）；"
        f"**不在本次证据中的引用：{len(check['fabricated'])} 个**"
        + (f"：{', '.join(f'`{c}`' for c in check['fabricated'])}" if check["fabricated"] else ""),
    ]
    if other:
        lines.append(
            f"- 引用了 {other} 文件（非本机构监管者）：{len(check['wrong_regulator'])} 个"
            + (f"：{', '.join(f'`{c}`' for c in check['wrong_regulator'])}（需人工确认是否适用）"
               if check["wrong_regulator"] else "")
        )
    lines.append(f"- 报告标注「当前知识库未覆盖」：{check['not_covered_flags']} 处")
    if check["citations"] == 0:
        lines.append("- ⚠️ 报告中没有识别到任何 Chunk ID 引用，请人工检查格式")
    lines.append("- 局限：只核对引用 ID 是否在证据中，不判断条款是否用对（适用性错误需人工复核）。")
    return "\n".join(lines)
