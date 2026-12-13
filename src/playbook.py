"""Guided intake + Action-First Operational Playbook, built deterministically.

Two parts, both offline and LLM-free:

1. Guided intake (compose_scenario): a beginner answers three plain-language prompts
   (client & ownership / money or virtual-asset flow / red flags & RM actions) plus
   "what kind of firm are you". The answers are assembled into one scenario text that
   the real retrieval engine (analyzer.analyze_scenario) can route.

2. Playbook (build_playbook): explicit keyword detectors find SIGNALS in the scenario
   (e.g. "RM plans to tell the client about reporting"). Each ACTION fires on signals
   and carries ANCHORS: a chunk ID in data/processed/chunks.json plus a verbatim phrase
   from that chunk. tests/test_playbook.py checks every phrase against the corpus, so
   an action cannot cite text that is not in the official documents.

Design choices (see RED_TEAM_REVIEW.md):
- Anchors point at the CORPUS, and each anchor is marked "retrieved this run" or "not
  retrieved this run". Tying actions only to retrieved chunks would make a safety step
  such as the tipping-off stop vanish whenever retrieval misses (holdout recall 4/9).
- Judgments the corpus leaves to people (is there suspicion? is this person a close
  associate? is the explanation satisfactory?) are never emitted as actions; they go to
  a separate "[Requires LLM / Human MLRO review]" list.
- No timings that are not in the text. "0-1 hr" appears nowhere in the guideline, so
  the first phase is "before anything else is executed", not a clock.
- Anchors are SFC AML/CFT Guideline (SFC-AML-2023) paragraphs. For an HKMA firm the
  playbook says so; HKMA AML-2 equivalents are not mapped.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from applicability_rules import INCOMING_RE, OUTGOING_RE, PUBLIC_ROLE, UNHOSTED_WORDS, scenario_relatives

BASE_DIR = Path(__file__).resolve().parent.parent
CHUNKS_PATH = BASE_DIR / "data" / "processed" / "chunks.json"

HUMAN_TAG = "[Requires LLM / Human MLRO review]"
AML = "SFC-AML-2023#para"

# --- 1. Guided intake ---------------------------------------------------------------

FIRM_TYPES = {
    "sfc_lc": "香港证监会持牌法团（券商 / 资产管理）",
    "sfc_vatp": "香港证监会持牌的虚拟资产交易平台（持牌法团）",
    "hkma_ai": "香港金管局认可机构（银行）",
}

# Each prompt: (label, why we ask, example). The "why" lines teach the beginner what an
# AML officer looks for; examples are written so the detectors below can find them.
INTAKE_QUESTIONS = [
    ("① 客户与股权结构", "合规第一步是弄清「到底是谁」：最终受益人、是否多层离岸、是否与公职人员有关。",
     "例：新客户为 BVI 投资控股公司，经两层离岸公司持有，最终受益人的兄弟是某国现任副部长；客户拒绝提供中间层股东名册。"),
    ("② 资金 / 虚拟资产流向", "钱从哪里来、到哪里去：是否本人账户、是否第三方、是否自托管钱包、是否缺汇款人信息。",
     "例：首笔 2,000 万港元经第三方公司银行账户汇入；或：客户要把 50 万 USDT 提到自己的冷钱包。"),
    ("③ 红旗 / 紧迫性 / 客户经理动作", "可疑信号与前线的打算：拆分交易、催促、客户经理想先问客户或等月底再报。",
     "例：两周内分 9 次赎回，每次略低于 12 万港元；客户经理准备先打电话告诉客户可能要上报警方，并等月底例会再讨论。"),
]


def compose_scenario(firm_type: str, client: str, flow: str, red_flags: str) -> str:
    """Assemble the three answers into one scenario text. Empty answers are skipped but
    reported by intake_gaps(), so the beginner sees what is missing."""
    firm = FIRM_TYPES.get(firm_type, firm_type).strip()
    parts = [f"我们是{firm}。"] if firm else []
    for label, text in (("客户与股权结构", client), ("资金/虚拟资产流向", flow), ("红旗/紧迫性/客户经理动作", red_flags)):
        text = (text or "").strip().rstrip("。.")
        if text:
            parts.append(f"{label}：{text}。")
    parts.append("请做初步合规风险筛查。")
    return "".join(parts)


def intake_gaps(client: str, flow: str, red_flags: str) -> list[str]:
    """Plain-language reminders for blank answers (teaching, not validation)."""
    gaps = []
    if not client.strip():
        gaps.append("未填写①：不知道客户与最终受益人是谁，受益所有人（4.3）与 PEP（4.11）相关动作无法触发。")
    if not flow.strip():
        gaps.append("未填写②：不知道资金/虚拟资产流向，第三方付款（第 11 章）与钱包转账（12.11/12.14）相关动作无法触发。")
    if not red_flags.strip():
        gaps.append("未填写③：没有红旗或前线动作，泄密（7.6）与报告时限（7.5/7.14）相关动作无法触发。")
    return gaps


# --- 2. Signals (deterministic detectors over the scenario text) --------------------

@dataclass(frozen=True)
class Signal:
    key: str
    label: str
    evidence: tuple[str, ...]  # the scenario words that fired it (shown to the user)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"[。；;!?！？\n]", text) if s.strip()]


def _matches(pattern: str, text: str) -> list[str]:
    return [m.group(0) for m in re.finditer(pattern, text, re.I)]


# key -> (label, regex). Regexes are deliberately narrow; a miss means "no deterministic
# action", which the UI states, never "no obligation".
_PATTERNS: dict[str, tuple[str, str]] = {
    "tipping_off_risk": (
        "前线打算向客户透露上报/调查",
        r"(告诉|告知|通知|提醒|暗示|透露)[^。；;]{0,30}(上报|报告|举报|警方|报警|STR|JFIU|调查)"
        r"|(tell|inform|warn|alert)\w*\s+(the\s+)?(customer|client)[^.;]{0,60}(report|police|investigat|STR|JFIU)",
    ),
    "delayed_reporting": (
        "打算延后上报（等月底/例会）",
        r"月底|月末|例会|下次会议|季度会议|等[^。；;]{0,12}(再|才)[^。；;]{0,10}(讨论|报告|上报)"
        r"|month[- ]end|next (compliance )?meeting|wait (until|for)[^.;]{0,30}(meeting|review)",
    ),
    "unusual_pattern": (
        "异常/拆分交易模式",
        r"分\s*\d+\s*(次|笔)|拆分|略低于|刚好低于|突然|异常|与以往不符"
        r"|just (below|under)|split (into|across)|structur(ing|ed)|sudden(ly)?|unusual",
    ),
    "third_party_funds": (
        "第三方付款 / 入金",
        r"第三方|不同人名下|他人名下|他人账户|别人(的)?账户|朋友[^。；;]{0,15}(转入|汇入|付|转给)"
        r"|third[- ]part(y|ies)|someone else'?s account|friend[^.;]{0,30}(send|transfer|pay)",
    ),
    "cdd_refusal": (
        "客户拒绝/无法提供尽调资料",
        r"(拒绝|不愿|不肯|无法|不能)(提供|出示|披露)[^。；;]{0,12}(股东名册|股权|受益|身份|证件|文件|资料|架构)"
        r"|(refus|declin|unable)\w*\s+to\s+(provide|disclose)[^.;]{0,30}(register|ownership|identity|document|beneficial)",
    ),
    "complex_ownership": (
        "多层 / 离岸股权结构",
        r"离岸|多层|两层|三层|英属维尔京|\bBVI\b|开曼|空壳|offshore|shell compan|layers? of",
    ),
    "high_risk_jurisdiction": (
        "高风险司法管辖区（FATF）",
        r"FATF|加强监察|灰名单|黑名单|高风险(国家|地区|司法管辖区)|grey list|black list|increased monitoring"
        r"|high(er)?[- ]risk jurisdiction",
    ),
    "unhosted_wallet": ("自托管 / 非托管钱包", "|".join(re.escape(w) for w in UNHOSTED_WORDS)),
    "va_missing_originator": (
        "转入的虚拟资产缺汇款人信息 / 来自无牌机构",
        r"(无法|不能|没有|未|拒绝)[^。；;]{0,10}(提供)?[^。；;]{0,6}(汇款人|发起人|转出方)[^。；;]{0,8}(姓名|信息|资料)"
        r"|未在任何地方持牌|无牌|未持牌|unlicensed|unregulated exchange"
        r"|(without|missing|no)\s+(the\s+)?(originator|sender)\s+(information|name|details)",
    ),
    "move_funds_instruction": (
        "客户指示转移资金 / 资产",
        r"提币|提现|提到|赎回|汇出|转出|付到|付给|转给|withdraw|redeem|redemption|transfer (out|to)|pay (out|to)",
    ),
    "urgency": ("客户催促 / 限时", r"尽快|今天内|当天|立即|马上|加急|急于|asap|urgent|today|immediately"),
    # "已开户" / "开户五年" describe an existing client, so bare "开户" is not enough.
    "new_onboarding": (
        "新客户开户",
        r"新客户|(拟|准备|计划|申请|希望)[^。；;]{0,10}开(立|户)|开立[^。；;]{0,8}账户"
        r"|onboard|new (customer|client)|open\w*\s+an?\s+(\w+\s+)?account",
    ),
    # Someone at the firm already suspects: internal reporting is then due, not optional.
    "staff_suspicion": ("员工已觉得可疑", r"可疑|怀疑|suspicious|suspect"),
}


def detect_signals(scenario: str) -> dict[str, Signal]:
    found: dict[str, Signal] = {}
    for key, (label, pattern) in _PATTERNS.items():
        hits = _matches(pattern, scenario)
        if hits:
            found[key] = Signal(key, label, tuple(dict.fromkeys(h.strip() for h in hits))[:4])

    # Direction of a VA transfer only counts in a sentence that names a VA/wallet.
    if "unhosted_wallet" in found:
        out_sent = [s for s in _sentences(scenario) if any(w.lower() in s.lower() for w in UNHOSTED_WORDS)
                    and OUTGOING_RE.search(s)]
        if out_sent:
            found["unhosted_outgoing"] = Signal("unhosted_outgoing", "向自托管钱包转出", (out_sent[0].strip()[:40],))
    if "va_missing_originator" in found and not INCOMING_RE.search(scenario):
        del found["va_missing_originator"]  # missing-originator rules are about incoming transfers

    # PEP link, reusing the applicability guard's closed family list (R1).
    rel = scenario_relatives(scenario)
    if rel["out"] and not rel["in"]:
        found["pep_relative_outside_list"] = Signal(
            "pep_relative_outside_list", "与公职人员的关系不在 PEP 家属清单内", tuple(sorted(set(rel["out"]))))
    elif rel["in"]:
        found["pep_family"] = Signal("pep_family", "PEP 家属（清单内关系）", tuple(sorted(set(rel["in"]))))
    else:
        roles = [w for w in PUBLIC_ROLE if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", scenario, re.I)]
        if roles:
            found["pep_direct"] = Signal("pep_direct", "客户/受益人本人可能担任公职", tuple(roles[:3]))
    return found


# --- 3. Actions with corpus anchors ------------------------------------------------

@dataclass(frozen=True)
class Anchor:
    chunk_id: str
    para: str   # human-readable paragraph label
    quote: str  # verbatim phrase from the chunk text (whitespace-normalised)


@dataclass(frozen=True)
class Action:
    id: str
    phase: str  # STOP | FOLLOW_UP | ESCALATE
    text: str
    anchors: tuple[Anchor, ...]
    when: Callable[[set[str]], bool]
    note: str = ""  # caveat the human must keep in mind


@dataclass(frozen=True)
class HumanCheck:
    id: str
    question: str
    why: str
    anchors: tuple[Anchor, ...] = ()
    when: Callable[[set[str]], bool] = lambda s: True


PHASES = {
    "STOP": "① 立即止损 / 暂停执行（在执行任何交易或联系客户之前）",
    "FOLLOW_UP": "② 前线跟进：向业务 / 客户经理索取的资料（可直接复制）",
    "ESCALATE": "③ 上报路径与法定时限（MLRO / 高级管理层 / JFIU）",
}

# Signals that mean suspicion already exists (E1) vs red flags an MLRO must assess (E1B).
SUSPICION_FORMED = {"staff_suspicion", "tipping_off_risk", "delayed_reporting"}
SUSPICION_SIGNALS = SUSPICION_FORMED | {"unusual_pattern", "cdd_refusal", "va_missing_originator", "third_party_funds"}
PEP_SIGNALS = {"pep_family", "pep_direct", "pep_relative_outside_list"}


def A(chunk: str, para: str, quote: str) -> Anchor:
    return Anchor(AML + chunk, para, quote)


ACTIONS: list[Action] = [
    # ① STOP
    Action("S1_NO_TIPPING_OFF", "STOP",
           "立即通知客户经理：不得向客户透露「可能上报 / 已上报 / 内部有怀疑」的任何信息。"
           "如确需向客户了解交易背景，只用标准尽调问题，且先与 MLRO 确认话术。",
           (A("7.4-7.6", "7.6", "The tipping-off provision includes circumstances where a suspicion has been raised "
              "internally within an FI, but has not yet been reported to the JFIU"),
            A("5.13-5.16", "5.16", "making enquiries to customers, when conducted properly and in good faith, "
              "will not constitute tipping-off")),
           lambda s: "tipping_off_risk" in s,
           note="5.16 区分「善意尽调询问」（不构成泄密）与「透露上报」（构成泄密）；问什么、问不问由 MLRO 决定。"),
    Action("S2_HOLD_THIRD_PARTY", "STOP",
           "暂停处理涉及第三方的入金或付款（不执行、不放行），直至完成第三方尽调并取得指定审批人批准。",
           (A("11.3", "11.3", "Third-party deposits or payments should be accepted only under exceptional "
              "and legitimate circumstances"),
            A("11.5-11.6", "11.5(c)", "obtaining the approval of the MIC of AML/CFT, another member of senior "
              "management with a relevant role at the FI with respect to AML/CFT, or MLRO")),
           lambda s: "third_party_funds" in s),
    Action("S3_NO_RELATIONSHIP_WITHOUT_CDD", "STOP",
           "在取得完整受益所有人资料前，不建立业务关系、不执行任何交易（已开户客户：由 MLRO 决定是否终止关系）。",
           (A("4.17-4.17.1", "4.17.1", "must not establish a business relationship or carry out any occasional "
              "transaction with that customer"),),
           lambda s: "cdd_refusal" in s),
    Action("S4_HOLD_UNHOSTED_OUT", "STOP",
           "暂缓向自托管钱包提币：先取得并记录 12.14.2 要求的汇款人/收款人信息，并完成钱包可靠性与所有权评估。",
           (A("12.14.2", "12.14.2", "Before an FI sends or receives virtual assets to or from an unhosted wallet "
              "on behalf of its customer"),
            A("12.14.3", "12.14.3 fn169", "putting the transfer to an unhosted wallet on hold, unless the FI is "
              "satisfied that the relevant unhosted wallet is reliable")),
           lambda s: "unhosted_outgoing" in s),
    Action("S5_HOLD_INCOMING_VA", "STOP",
           "转入的虚拟资产暂不计入客户可用余额，直至补齐汇款人信息，或由 MLRO 决定退回 / 限制。",
           (A("12.11.24", "12.11.24 fn157", "consider preventing the relevant virtual assets from being made "
              "available to the recipient until the missing information is obtained"),
            A("12.11.22", "12.11.22(b)", "whether and when to execute, suspend")),
           lambda s: "va_missing_originator" in s,
           note="12.11.22–24 的主语是 instructed institution；对方是否算「机构」（无牌海外交易所 vs 个人钱包）需人工判断。"),
    Action("S6_NO_ACCOUNT_BEFORE_VERIFICATION", "STOP",
           "不因客户催促而「先开户、后核实」：身份与受益所有人核实须在建立业务关系之前或期间完成，"
           "延后核实只在 4.7.1(a)–(c) 三项条件同时满足时才允许。",
           (A("4.7-4.7.2", "4.7.1", "verify the identity of a customer and any beneficial owner of the customer "
              "before or during the course of establishing a business relationship"),),
           lambda s: {"new_onboarding", "urgency"} <= s),

    # ② FOLLOW-UP (questions for the RM / business to collect)
    Action("F1_OWNERSHIP_CHART", "FOLLOW_UP",
           "请提供客户完整股权架构图（逐层到最终自然人），以及每一层公司的股东名册 / 重要控制人登记册。",
           (A("4.3-4.3.2", "4.3.1", "An FI must identify any beneficial owner in relation to a customer"),
            A("4.3-4.3.2", "4.3.2 fn28", "register of beneficial owners"),
            A("4.3.3-4.3.4", "4.3.4", "pay attention to who has ultimate ownership or control over the customer")),
           lambda s: bool({"complex_ownership", "cdd_refusal"} & s)),
    Action("F2_THIRD_PARTY_REASON", "FOLLOW_UP",
           "请说明付款方 / 收款方与客户的关系、为何不使用客户本人名下账户，并提供第三方的身份证明文件。",
           (A("11.5-11.6", "11.5(a)", "critically evaluating the reasons and the need for third-party deposits "
              "or payments"),
            A("11.5-11.6", "11.5(b)(ii)", "ascertain the relationship between the third parties and the customers")),
           lambda s: "third_party_funds" in s),
    Action("F3_TRANSACTION_PURPOSE", "FOLLOW_UP",
           "请了解近期交易的背景与目的（只用标准尽调问题，不提及任何上报或内部怀疑）。",
           (A("5.13-5.16", "5.13", "examining the background and purposes of the transactions"),),
           lambda s: "unusual_pattern" in s),
    Action("F4_SOURCE_OF_WEALTH", "FOLLOW_UP",
           "请提供最终受益人的财富来源（source of wealth）与本次资金来源（source of funds）的证明文件。",
           (A("4.11.12-4.11.13", "4.11.12(b)", "source of wealth and the source of the funds"),),
           lambda s: bool({"pep_family", "pep_direct"} & s),
           note="4.11.12 只在确认是非香港 PEP 时适用；身份的判断见下方人工复核项。"),
    Action("F5_CLOSE_ASSOCIATE_FACTS", "FOLLOW_UP",
           "请确认最终受益人与该公职人员之间是否有密切业务往来，或共同持有任何法人 / 信托"
           "（用于判断是否属于「密切关联人」，不是家属）。",
           (A("4.11.7-4.11.9", "4.11.8(a)", "an individual who has close business relations with a person falling "
              "under paragraph 4.11.7(a)"),),
           lambda s: "pep_relative_outside_list" in s),
    Action("F6_WALLET_OWNERSHIP", "FOLLOW_UP",
           "请客户提供该自托管钱包由其本人拥有或控制的证明，以及收款人姓名等信息。",
           (A("12.14.3", "12.14.3(b)", "assessment results of the ownership or control of the unhosted wallet"),),
           lambda s: "unhosted_outgoing" in s),
    Action("F7_MISSING_ORIGINATOR", "FOLLOW_UP",
           "请客户说明转出方是谁、与客户的关系；并向转出方机构索取缺失的汇款人信息。",
           (A("12.11.23", "12.11.23", "must as soon as reasonably practicable obtain the missing information from "
              "the instructing institution"),),
           lambda s: "va_missing_originator" in s),

    # ③ ESCALATE
    Action("E1_INTERNAL_REPORT_NOW", "ESCALATE",
           "今天就向 MLRO 提交内部报告（附客户资料与引起怀疑的事实），不经与合规无关的主管过滤。",
           (A("7.13-7.17", "7.13(b)", "all internal reports must reach the MLRO without undue delay"),
            A("7.13-7.17", "7.14", "under no circumstances should reports raised by staff be filtered out by "
              "supervisors or managers"),
            A("7.13-7.17", "7.16", "sufficient details of the customer concerned and the information giving rise "
              "to the suspicion")),
           lambda s: bool(SUSPICION_FORMED & s)),
    Action("E1B_MLRO_ASSESS", "ESCALATE",
           "把上述红旗事实交 MLRO 评估是否构成怀疑；任何员工一旦形成怀疑，须立即提交内部报告，不经无关主管过滤。",
           (A("7.13-7.17", "7.13(b)", "all internal reports must reach the MLRO without undue delay"),
            A("7.13-7.17", "7.14", "under no circumstances should reports raised by staff be filtered out by "
              "supervisors or managers")),
           lambda s: bool(SUSPICION_SIGNALS & s) and not (SUSPICION_FORMED & s)),
    Action("E2_NO_MONTH_END_WAIT", "ESCALATE",
           "不要等月底或例会：报告义务是「在合理可行时尽快」，从首次产生怀疑时起算。",
           (A("7.4-7.6", "7.5(b)", "the STR must be made as soon as reasonably practical after the suspicion was "
              "first identified"),
            A("7.13-7.17", "7.14", "The legal obligation is to report as soon as it is reasonable to do so")),
           lambda s: "delayed_reporting" in s),
    Action("E3_ASSESS_CDD_FAILURE", "ESCALATE",
           "由 MLRO 评估「无法完成尽调」本身是否构成怀疑；如构成，向 JFIU 提交 STR。",
           (A("4.17-4.17.1", "4.17.1", "assess whether this failure provides grounds for knowledge or suspicion"),),
           lambda s: "cdd_refusal" in s),
    Action("E4_HIGH_RISK_SENIOR_APPROVAL", "ESCALATE",
           "按高风险情形处理：建立或继续业务关系前须取得高级管理层批准。",
           (A("4.13-4.13.1", "4.13.1", "jurisdictions identified by the FATF as having strategic AML/CFT "
              "deficiencies"),
            A("4.9-4.9.2", "4.9.2(a)", "obtaining the approval of senior management to establish a business "
              "relationship")),
           lambda s: "high_risk_jurisdiction" in s,
           note="是否属于「高风险情形」及该司法管辖区当前是否在 FATF 名单上，语料未提供名单，需人工确认。"),
    Action("E5_PEP_SENIOR_APPROVAL", "ESCALATE",
           "确认为非香港 PEP 后：建立或继续业务关系前须取得高级管理层批准，并加强持续监察。",
           (A("4.11.12-4.11.13", "4.11.12(a)", "obtaining approval from its senior management for establishing or "
              "continuing such business relationship"),),
           lambda s: bool({"pep_family", "pep_direct"} & s)),
    Action("E6_URGENT_STR_FLAG", "ESCALATE",
           "如提交 STR：在报告中注明紧急情况（客户已指示转移资金 / 资产），特殊情况下考虑先电话通知 JFIU。",
           (A("7.20-7.22", "7.22", "where a customer has instructed the FI to move funds"),),
           lambda s: "move_funds_instruction" in s and bool(SUSPICION_SIGNALS & s)),
]

HUMAN_CHECKS: list[HumanCheck] = [
    HumanCheck("H1_SUSPICION_DECISION",
               "是否已形成「知悉或怀疑」、是否向 JFIU 提交 STR？",
               "这是 MLRO 的判断，规则与模型都不能代替；决定不报告时须记录理由。",
               (A("7.20-7.22", "7.20", "If after completing the review of the internal report, the MLRO decides"),
                A("7.20-7.22", "7.21", "keep proper records of the deliberations and actions taken"))),
    HumanCheck("H2_CLOSE_ASSOCIATE",
               "最终受益人是否属于该公职人员的「密切关联人」（4.11.8）？",
               "场景中的关系不在 4.11.7(b) 家属封闭清单内，不能直接按 PEP 处理，也不能直接排除。",
               (A("4.11.7-4.11.9", "4.11.7(b)", "a spouse, a partner, a child or a parent of an individual falling "
                  "within paragraph (a) above"),),
               lambda s: "pep_relative_outside_list" in s),
    HumanCheck("H3_PEP_SENIORITY",
               "该公职是否「显要」（prominent）？中级或更低级别官员不属于 PEP。",
               "语料只给出类别，没有职级表；需人工按职位判断。",
               (A("4.11.7-4.11.9", "4.11.7(a)(ii)", "does not include a middle-ranking or more junior official"),),
               lambda s: bool(PEP_SIGNALS & s)),
    HumanCheck("H4_EXPLANATION",
               "客户的解释是否「令人满意」？",
               "5.14/5.15 把结论交给机构判断；无法得到满意解释时可能构成怀疑。",
               (A("5.13-5.16", "5.15", "where the FI cannot obtain a satisfactory explanation"),),
               lambda s: "unusual_pattern" in s),
    HumanCheck("H5_FATF_LIST",
               "该司法管辖区当前是否在 FATF 名单上？属于「加强监察」还是「呼吁采取行动」？",
               "语料不含 FATF 当期名单；本工具不凭记忆判断。", (),
               lambda s: "high_risk_jurisdiction" in s),
]


# --- 4. Build -------------------------------------------------------------------------

def _norm(text: str) -> str:
    text = text.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    return re.sub(r"\s+", " ", text).strip()


_CORPUS: dict[str, str] | None = None


def load_corpus(path: Path = CHUNKS_PATH) -> dict[str, str]:
    global _CORPUS
    if _CORPUS is None:
        _CORPUS = {c["chunk_id"]: _norm(c["text"]) for c in json.loads(path.read_text(encoding="utf-8"))}
    return _CORPUS


def verify_anchor(anchor: Anchor, corpus: dict[str, str]) -> bool:
    return _norm(anchor.quote) in corpus.get(anchor.chunk_id, "")


def _anchor_view(anchor: Anchor, corpus: dict[str, str], retrieved: set[str]) -> dict[str, Any]:
    return {"chunk_id": anchor.chunk_id, "para": anchor.para, "quote": anchor.quote,
            "verified": verify_anchor(anchor, corpus), "retrieved": anchor.chunk_id in retrieved}


def build_playbook(
    scenario: str,
    retrieved_chunks: list[dict[str, Any]] | None = None,
    firm_regulator: str | None = None,
    llm_used: bool = False,
    corpus: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Deterministic playbook for a scenario. Every action's anchors are checked
    against the corpus at run time too; an action whose quote is not found is not
    shown as an action but reported under "unverified" (should never happen: tests)."""
    corpus = corpus if corpus is not None else load_corpus()
    retrieved = {c["chunk_id"] for c in (retrieved_chunks or [])}
    signals = detect_signals(scenario)
    keys = set(signals)

    phases: dict[str, list[dict[str, Any]]] = {p: [] for p in PHASES}
    unverified: list[str] = []
    used_chunks: set[str] = set()
    for act in ACTIONS:
        if not act.when(keys):
            continue
        anchors = [_anchor_view(a, corpus, retrieved) for a in act.anchors]
        if not all(a["verified"] for a in anchors):
            unverified.append(act.id)
            continue
        used_chunks.update(a["chunk_id"] for a in anchors)
        phases[act.phase].append({"id": act.id, "text": act.text, "anchors": anchors, "note": act.note})

    human = [{"id": h.id, "question": h.question, "why": h.why,
              "anchors": [_anchor_view(a, corpus, retrieved) for a in h.anchors]}
             for h in HUMAN_CHECKS if h.when(keys)]

    caveats = [f"本工具只识别 {len(_PATTERNS)} 类关键词信号；没有出现的动作 ≠ 没有义务。"]
    if not llm_used:
        caveats.append(f"本次未调用 LLM：检索到但未被任何动作引用的条款，需要 LLM 综合或人工阅读 {HUMAN_TAG}。")
    if firm_regulator == "HKMA":
        caveats.append("动作依据为证监会 AML/CFT 指引（SFC-AML-2023）段落；金管局 AML-2 对应段落尚未映射，银行须人工对照。")
    elif firm_regulator is None:
        caveats.append("场景没有说明本机构的监管者；动作依据默认按证监会 AML/CFT 指引，请在场景中写明机构类型。")

    return {
        "signals": signals,
        "phases": phases,
        "human_checks": human,
        "unverified_actions": unverified,
        "other_retrieved": [c for c in (retrieved_chunks or []) if c["chunk_id"] not in used_chunks],
        "caveats": caveats,
    }


def playbook_markdown(pb: dict[str, Any]) -> str:
    """Copy-paste version (for email / case notes)."""
    lines = ["# 操作手册（确定性规则生成，非 LLM 输出）", ""]
    for phase, title in PHASES.items():
        lines.append(f"## {title}")
        items = pb["phases"][phase]
        if not items:
            lines.append(f"- 未识别到确定性动作 {HUMAN_TAG}")
        for i, it in enumerate(items, 1):
            cites = "；".join(f"{a['para']}「{a['quote']}」" for a in it["anchors"])
            lines.append(f"{i}. {it['text']}")
            lines.append(f"   - 依据 SFC AML/CFT Guideline {cites}")
            if it["note"]:
                lines.append(f"   - 注意：{it['note']}")
        lines.append("")
    lines.append(f"## ④ 必须由人判断的事项 {HUMAN_TAG}")
    for h in pb["human_checks"]:
        lines.append(f"- {h['question']} —— {h['why']}")
    lines.append("")
    lines.extend(f"> {c}" for c in pb["caveats"])
    return "\n".join(lines)
