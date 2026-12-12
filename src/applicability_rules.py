"""Applicability guard: deterministic post-checks for "real citation, wrong situation".

check_citations (citations.py) proves a cited paragraph was in the evidence. It cannot
tell whether that paragraph applies to THIS scenario. The errors left in real reports
(LEARNING_LOG, case 4 and case 5) are of that kind. This module checks a few closed
definitions with explicit, auditable rule tables. Every table entry carries the official
paragraph it comes from, and tests/test_applicability_rules.py re-checks each quoted
phrase against data/processed/chunks.json, so the tables cannot drift from the corpus.

Rules (SFC AML/CFT Guideline 2023 = SFC-AML-2023; HKMA AML-2 2023 = HKMA-AML2-2023):
  R1 PEP_FAMILY   the scenario links a person to a public-office holder through a
                  relative OUTSIDE the closed family list (e.g. a brother), and the report
                  applies PEP measures without addressing the definition (4.11.7(b),
                  close associate 4.11.8).
  R2 UNHOSTED     a report unit about an unhosted / self-custody wallet cites the
                  institution-to-institution travel-rule paragraphs (12.11.5-12.11.24,
                  12.12, 12.13); 12.11.3 sends unhosted-wallet transfers to 12.14.
  R3 VA_ROLE      a unit about an INCOMING transfer applies paragraphs whose subject is
                  only the ordering institution (or an outgoing one applies only
                  beneficiary-institution paragraphs).
  R4 CURRENCY     the report states the $8,000 threshold in US dollars; the evidence says
                  "$8,000" with no "US".  Low severity: a wording error, not scope.

Deliberately NOT covered (the corpus does not define them, so a rule would rest on
outside knowledge): FATF grey vs black list (4.13 vs 4.14), "$ means HKD", whether a
"deputy minister" is senior enough under 4.11.7(a)(ii).

Output is advisory: warnings for a human reviewer, never a change to the report text.
"""

from __future__ import annotations

import re
from typing import Any

# --- Rule tables (each with its official source) ----------------------------------

# 4.11.7(b) / 4.11.20(b) / 4.11.21(b); HKMA 4.9.7(b): "a spouse, a partner, a child or
# a parent of an individual falling within paragraph (a) above, or a spouse or a partner
# of a child of such an individual". Anything else is NOT a family member; it can only
# make someone a PEP through the close-associate test (4.11.8 / HKMA 4.9.8).
PEP_FAMILY_SOURCE = {
    "SFC-AML-2023": ["4.11.7", "4.11.20", "4.11.21"],
    "HKMA-AML2-2023": ["4.9.7", "4.9.14", "4.9.15"],
}
PEP_FAMILY_QUOTE = "a spouse, a partner, a child or a parent of an individual falling within paragraph (a) above, or a spouse or a partner of a child of such an individual"

# Relatives inside the closed list (no R1 warning). Longest terms are matched first.
FAMILY_IN = [
    "配偶", "妻子", "丈夫", "太太", "老婆", "老公", "伴侣", "子女", "儿子", "女儿", "孩子",
    "父母", "父亲", "母亲", "爸爸", "妈妈", "女婿", "儿媳",
    "spouse", "wife", "husband", "partner", "child", "children", "son", "daughter",
    "parent", "father", "mother", "son-in-law", "daughter-in-law",
]
# Relatives outside the list: siblings, in-laws other than a child's spouse, extended family.
FAMILY_OUT = [
    "兄弟姐妹", "兄弟", "姐妹", "哥哥", "弟弟", "姐姐", "妹妹", "胞兄", "胞弟", "胞姐", "胞妹",
    "堂兄", "堂弟", "表兄", "表弟", "表姐", "表妹", "叔叔", "伯父", "舅舅", "姑姑", "姨妈", "阿姨",
    "侄子", "侄女", "外甥", "祖父", "祖母", "外公", "外婆", "孙子", "孙女", "岳父", "岳母",
    "公公", "婆婆", "姐夫", "妹夫", "嫂子", "弟媳",
    "brother", "sister", "sibling", "cousin", "uncle", "aunt", "nephew", "niece",
    "grandfather", "grandmother", "grandparent", "grandson", "granddaughter", "grandchild",
    "father-in-law", "mother-in-law", "brother-in-law", "sister-in-law",
    # a business partner can only be a close associate (4.11.8), never family (4.11.7(b))
    "business partner", "合伙人", "生意伙伴", "商业伙伴",
]
# Public-function words from 4.11.7(a)(i) and common Chinese equivalents.
PUBLIC_ROLE = [
    "副部长", "部长", "总统", "总理", "首相", "议员", "法官", "将军", "大使", "省长", "州长",
    "市长", "国企高管", "政府高官", "高级官员", "政治人物", "政要", "PEP",
    "minister", "president", "prime minister", "senator", "legislator", "judge",
    "military official", "ambassador", "governor", "mayor", "politician", "head of state",
    "head of government", "state-owned",
]
# "president of a private company" is not a public function: a sentence with corporate
# words and no state words is skipped.
CORPORATE = ["私人公司", "私营", "民营", "公司", "集团", "企业", "company", "corporation", "ltd", "inc", "private firm"]
STATE = ["国家", "政府", "国有", "国企", "部长", "议会", "state", "government", "minist", "parliament", "public"]

# Paragraphs that decide PEP status vs paragraphs that impose PEP measures.
PEP_DEFINITION_PARAS = {
    "SFC-AML-2023": {"4.11.7", "4.11.8", "4.11.20", "4.11.21"},
    "HKMA-AML2-2023": {"4.9.7", "4.9.8", "4.9.14", "4.9.15"},
}
# 4.11.12: "When an FI knows that a customer or beneficial owner of a customer is a
# non-Hong Kong PEP, it should ... apply all the following measures"; 4.11.16 extends
# them to family members and close associates. HKMA equivalents 4.9.10/4.9.11/4.9.18/4.9.23.
PEP_MEASURE_PARAS = {
    "SFC-AML-2023": {"4.11.12", "4.11.13", "4.11.16"},
    "HKMA-AML2-2023": {"4.9.10", "4.9.11", "4.9.18", "4.9.23"},
}

# 12.11.3: "Paragraphs 12.11.5 to 12.11.24, 12.12 and 12.13 apply to virtual asset
# transfers to or from an institution ... Requirements that apply to virtual asset
# transfers to or from unhosted wallets are set out in paragraphs 12.14."
UNHOSTED_SOURCE = ("SFC-AML-2023", "12.11.3")
UNHOSTED_QUOTE = "Requirements that apply to virtual asset transfers to or from unhosted wallets are set out in paragraphs 12.14"
UNHOSTED_WORDS = ["自托管", "非托管", "冷钱包", "私人钱包", "个人钱包", "unhosted", "self-hosted",
                  "self-custody", "self custody", "cold wallet", "private wallet"]

# Role of each travel-rule paragraph, from its opening words in SFC-AML-2023
# (the phrase is checked against the corpus by the tests).
VA_ROLE = {
    "12.11.5": ("ordering", "an ordering institution must obtain and record"),
    "12.11.6": ("ordering", "an ordering institution must obtain and record"),
    "12.11.9": ("ordering", "An ordering institution must submit"),
    "12.11.10": ("ordering", "the ordering institution must submit"),
    "12.11.12": ("ordering", "the ordering institution should store and submit"),
    "12.11.13": ("ordering", "the ordering institution should submit"),
    "12.11.14": ("ordering", "An ordering institution should keep records"),
    "12.11.15": ("ordering", "an ordering institution must ensure that the required originator"),
    "12.11.16": ("ordering", "an ordering institution must verif"),
    "12.11.17": ("ordering", "The ordering institution should not execute"),
    "12.11.18": ("intermediary", "An intermediary institution must ensure"),
    "12.11.19": ("intermediary", "an intermediary institution should transmit"),
    "12.11.20": ("beneficiary", "A beneficiary institution must obtain and record"),
    "12.11.21": ("beneficiary", "a beneficiary institution should verify"),
    "12.11.22": ("instructed", "A beneficiary institution or an intermediary institution"),
    "12.11.23": ("instructed", "if an instructing institution does not submit"),
    "12.11.24": ("instructed", "If the instructed institution is aware"),
}
# Direction is read from transfer-specific phrases: bare "收到"/"接收" also describe an
# institution receiving *information* ("接收机构收到完整信息").
_ASSET = r"(转账|BTC|USDT|ETH|虚拟资产|币|资金|transfer|virtual asset)"
INCOMING_RE = re.compile(rf"转入|转进|汇入|入金|充值|存入|(接收|收到)[^，。|]{{0,12}}{_ASSET}|incoming|"
                         rf"receiv\w*[^.;|]{{0,25}}{_ASSET}|deposit", re.I)
OUTGOING_RE = re.compile(rf"转出|提币|提现|提到|汇出|出金|转给|(发送|发出)[^，。|]{{0,12}}{_ASSET}|outgoing|"
                         rf"withdraw|send\w*[^.;|]{{0,25}}{_ASSET}", re.I)

# Phrases that mark a statement as conditional or as a non-application.
CONDITIONAL = ["若", "如果", "如属", "假如", "是否", "待确认", "待核实", "需确认", "可能", "倘若", "if ", "whether", "may "]
# Negations must be about the rule itself: a generic list ("不在") hid real errors, e.g.
# "冷钱包（不在任何交易所）" in case 5's own scenario.
PEP_NEGATION = re.compile(r"(不属于|并非|不是|不构成|不应被?认定为?|不能认定为?)[^，。|]{0,10}(PEP|政治人物|家属|家庭成员)"
                          r"|not (a |an )?(non-hong kong )?(PEP|family member)", re.I)
SCOPE_NEGATION = re.compile(r"不适用|并不适用|does not apply|do not apply|not applicable", re.I)
# Role names contain direction words ("接收机构"); strip them before reading direction.
ROLE_NAMES = re.compile(r"接收机构|受益机构|收款机构|汇款机构|发起机构|中介机构|(beneficiary|ordering|intermediary|"
                        r"instructed|instructing) institutions?", re.I)
CERTAIN = ["明确属于", "属于“非香港PEP”", "属于非香港PEP", "属于PEP", "即为PEP", "构成PEP", "必须", "须", "is a PEP", "must"]

# --- Parsing helpers --------------------------------------------------------------

_PARA = r"\d{1,2}(?:\.\d{1,3}){1,3}"
_CHUNK_CITE = re.compile(rf"([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)#para({_PARA})(?:-({_PARA}))?")
_BARE_CITE = re.compile(rf"(?:para(?:graph)?s?|段落?|第)\s*({_PARA})(?:\s*(?:-|至|to)\s*({_PARA}))?"
                        rf"((?:\s*[,，、及和]\s*{_PARA})*)", re.IGNORECASE)


def _key(p: str) -> tuple[int, ...]:
    return tuple(int(x) for x in p.split("."))


def cited_ranges(text: str, default_doc: str = "SFC-AML-2023") -> list[tuple[str, tuple, tuple]]:
    """(doc, lo, hi) for every paragraph citation, chunk-ID style or bare "Para 12.11.15"."""
    out: list[tuple[str, tuple, tuple]] = []
    for doc, lo, hi in _CHUNK_CITE.findall(text):
        out.append((doc, _key(lo), _key(hi or lo)))
    stripped = _CHUNK_CITE.sub(" ", text)  # don't double-count "#para..." as bare
    for lo, hi, rest in _BARE_CITE.findall(stripped):
        out.append((default_doc, _key(lo), _key(hi or lo)))
        for extra in re.findall(_PARA, rest):
            out.append((default_doc, _key(extra), _key(extra)))
    return out


def _cites_any(ranges, doc: str, paras: set[str]) -> bool:
    keys = [_key(p) for p in paras]
    return any(d == doc and any(lo <= k <= hi for k in keys) for d, lo, hi in ranges)


def _has(text: str, words: list[str]) -> list[str]:
    low = text.lower()
    return [w for w in words if w.lower() in low]


def _has_word(text: str, words: list[str]) -> list[str]:
    """Like _has, but English terms need word boundaries ("son" must not match "reason")."""
    low = text.lower()
    hits = []
    for w in sorted(words, key=len, reverse=True):
        wl = w.lower()
        if re.fullmatch(r"[a-z\- ]+", wl):
            if re.search(rf"(?<![a-z]){re.escape(wl)}s?(?![a-z])", low):
                hits.append(w)
        elif wl in low:
            hits.append(w)
    return hits


_CITE_ONLY = re.compile(r"^[\s`\[\]()（）*]*([A-Z][A-Z0-9-]*#para|para|段|第)[^\u4e00-\u9fff]*$", re.I)


def units_with_context(report: str, level: str = "clause") -> list[tuple[str, bool]]:
    """(unit, is_question). A table row stays whole (fact and citation sit in different
    cells). Prose: level "clause" splits a line on 。；;、 so one bullet listing two
    topics isn't merged; level "line" keeps the line (direction words and citations
    are often in different clauses). A fragment that is only a citation is glued to
    the clause before it. is_question: the line asks something (missing-fact items
    asking "是否属于PEP？" are the behaviour we want, not an error)."""
    out: list[tuple[str, bool]] = []
    for line in report.splitlines():
        s = line.strip()
        if not s or re.fullmatch(r"\|?[\s:\-|]+\|?", s):
            continue
        is_q = (not s.startswith("|")) and bool(re.search(r"[？?]|是否|whether", s, re.I))
        if s.startswith("|") or level == "line":
            out.append((s, is_q))
            continue
        parts: list[str] = []
        for p in re.split(r"[。；;、]", s):
            if not p.strip():
                continue
            if parts and _CITE_ONLY.match(p):
                parts[-1] += " " + p
            else:
                parts.append(p)
        out.extend((p, is_q) for p in parts)
    return out


def split_units(report: str) -> list[str]:
    return [u for u, _ in units_with_context(report)]


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"[。；;!?！？\n]", text) if s.strip()]


# --- Rules -------------------------------------------------------------------------

def _warning(rule, severity, basis, unit, message) -> dict[str, Any]:
    return {"rule": rule, "severity": severity, "basis": basis,
            "excerpt": re.sub(r"\s+", " ", unit)[:160], "message": message}


def scenario_relatives(scenario: str) -> dict[str, list[str]]:
    """Relatives mentioned in the same sentence as a public-office word."""
    found = {"in": [], "out": []}
    for sent in _sentences(scenario):
        if not _has_word(sent, PUBLIC_ROLE):
            continue
        if _has_word(sent, CORPORATE) and not _has(sent, STATE):
            continue
        out = _has_word(sent, FAMILY_OUT)
        inside = _has_word(sent, FAMILY_IN)
        # A word inside a longer term on the other list belongs to that term:
        # "father" in "father-in-law" (out), "partner" in "business partner" (out),
        # "son" in "son-in-law" (in, and not "brother-in-law"-style out).
        inside = [w for w in inside if not any(w.lower() in o.lower() and w.lower() != o.lower() for o in out)]
        out = [o for o in out if not any(o.lower() in w.lower() and o.lower() != w.lower() for w in inside)]
        found["out"] += out
        found["in"] += inside
    return found


def check_pep_family(scenario: str, report: str, evidence_ids: set[str] | None = None) -> list[dict]:
    rel = scenario_relatives(scenario)
    if not rel["out"] or rel["in"]:
        return []  # no out-of-list relative, or an in-list one also present: nothing to guard
    ranges = cited_ranges(report)
    addressed = any(_cites_any(ranges, d, ps) for d, ps in PEP_DEFINITION_PARAS.items()) or bool(
        _has(report, ["密切关联人", "密切联系人", "close associate", "家属定义", "家庭成员定义", "家属范围"])
        or re.search(r"(兄弟|姐妹|sibling|brother|sister)[^。\n|]{0,20}(不属于|不在|不包括|not)", report, re.I)
    )
    if addressed:
        return []
    warnings = []
    for unit, is_q in units_with_context(report):
        u_ranges = cited_ranges(unit)
        applies = any(_cites_any(u_ranges, d, ps) for d, ps in PEP_MEASURE_PARAS.items()) or bool(
            re.search(r"(属于|即为|构成|认定为|视为|当作|按)[^|。]{0,12}(PEP|政治人物)|PEP\s*(措施|审查|强化)|is a (non-hong kong )?PEP", unit, re.I))
        if not applies or is_q or PEP_NEGATION.search(unit):
            continue
        certain = bool(_has(unit, CERTAIN)) and not _has(unit, CONDITIONAL)
        sev = "high" if certain or "🔴" in unit and not _has(unit, CONDITIONAL) else "medium"
        missing = ""
        if evidence_ids is not None and not any(
            cid.startswith("SFC-AML-2023#para4.11.7") or cid.startswith("HKMA-AML2-2023#para4.9.7") for cid in evidence_ids
        ):
            missing = " 定义段落 4.11.7 不在本次证据中。"
        warnings.append(_warning(
            "R1_PEP_FAMILY", sev, "SFC-AML-2023 4.11.7(b), 4.11.8 (HKMA-AML2-2023 4.9.7(b), 4.9.8)", unit,
            f"场景中的关系为「{'、'.join(sorted(set(rel['out'])))}」，不在 PEP 家属封闭清单（配偶、伴侣、子女、父母、子女的配偶/伴侣）内；"
            f"只有符合 4.11.8 密切关联人定义才可能属于 PEP。本句套用了 PEP 措施，但报告没有处理这一定义。{missing}"))
    return warnings


def check_unhosted_scope(report: str) -> list[dict]:
    travel = {f"12.11.{n}" for n in range(5, 25)}
    warnings = []
    for unit, is_q in units_with_context(report):
        if not _has(unit, UNHOSTED_WORDS) or is_q or SCOPE_NEGATION.search(unit):
            continue
        ranges = cited_ranges(unit)
        hit_travel = _cites_any(ranges, "SFC-AML-2023", travel)
        hit_1213 = any(d == "SFC-AML-2023" and lo[:2] in ((12, 12), (12, 13)) for d, lo, hi in ranges)
        if hit_travel or hit_1213:
            warnings.append(_warning(
                "R2_UNHOSTED", "high", "SFC-AML-2023 12.11.3, 12.14", unit,
                "本句讨论自托管/非托管钱包，却引用了机构间转账的旅行规则段落（12.11.5–12.11.24 / 12.12 / 12.13）；"
                "12.11.3 规定这些段落适用于与机构之间的转账，自托管钱包转账适用 12.14。"))
    return warnings


def check_va_role(report: str) -> list[dict]:
    warnings = []
    for unit, is_q in units_with_context(report, level="line"):
        if _has(unit, UNHOSTED_WORDS) or is_q or SCOPE_NEGATION.search(unit):
            continue  # unhosted transfers are R2's job
        plain = ROLE_NAMES.sub(" ", unit)
        incoming, outgoing = bool(INCOMING_RE.search(plain)), bool(OUTGOING_RE.search(plain))
        if incoming == outgoing:
            continue  # neither or both directions: role cannot be decided from this unit
        wrong_role = "ordering" if incoming else "beneficiary"
        for d, lo, hi in cited_ranges(unit):
            if d != "SFC-AML-2023":
                continue
            roles = [r for p, (r, _) in VA_ROLE.items() if lo <= _key(p) <= hi]
            if roles and all(r == wrong_role for r in roles):
                para = ".".join(map(str, lo)) + ("" if lo == hi else "-" + ".".join(map(str, hi)))
                right = "beneficiary institution（12.11.20–12.11.24）" if incoming else "ordering institution（12.11.5–12.11.17）"
                warnings.append(_warning(
                    "R3_VA_ROLE", "medium", f"SFC-AML-2023 {para} ({wrong_role} institution)", unit,
                    f"本句讨论{'转入' if incoming else '转出'}的虚拟资产转账，但引用的 {para} 主语是 {wrong_role} institution；"
                    f"本机构在此交易中应为 {right}。"))
    return warnings


def check_currency(report: str) -> list[dict]:
    warnings = []
    for unit in split_units(report):
        if re.search(r"8,?000\s*(美元|美金|USD|US\$|U\.S\. dollars?)|(USD|US\$)\s*8,?000", unit, re.I):
            warnings.append(_warning(
                "R4_CURRENCY", "low", "SFC-AML-2023 12.11.5, 12.14.2 (\"$8,000\")", unit,
                "官方原文写作「$8,000」，没有写美元；报告把门槛写成美元，属于无依据的换算/表述。"))
    return warnings


def check_applicability(scenario: str, report: str, evidence_ids: set[str] | None = None) -> list[dict]:
    """All rules; returns warnings sorted high -> low."""
    ws = (check_pep_family(scenario, report, evidence_ids) + check_unhosted_scope(report)
          + check_va_role(report) + check_currency(report))
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(ws, key=lambda w: order[w["severity"]])


def format_applicability(warnings: list[dict]) -> str:
    lines = ["", "### 适用性风险提示（程序规则 R1–R4，非模型输出）"]
    if not warnings:
        lines.append("- 未触发。已检查：PEP 家属封闭清单、自托管钱包适用范围、虚拟资产转账机构角色、门槛币种。"
                     "未检查的适用性问题仍需人工复核。")
        return "\n".join(lines)
    icon = {"high": "🔴", "medium": "🟡", "low": "🟢"}
    for w in warnings:
        lines.append(f"- {icon[w['severity']]} **{w['rule']}**（依据 {w['basis']}）：{w['message']}")
        lines.append(f"  - 触发语句：「{w['excerpt']}」")
    lines.append("- 这些提示由确定性规则生成，可能误报或漏报；最终判断由合规官作出。")
    return "\n".join(lines)
