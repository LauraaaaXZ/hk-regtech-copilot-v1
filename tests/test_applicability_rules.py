"""Unit tests for src/applicability_rules.py (offline, no LLM).

Groups: (A) rule tables re-checked against the official corpus; (B) R1 PEP family;
(C) R2 unhosted wallets; (D) R3 VA transfer roles; (E) R4 currency; (F) parsing and
the formatted block. Real-report excerpts are quoted from outputs/ (git-ignored).
"""
import json
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "src"))
import applicability_rules as ar  # noqa: E402

CASE4 = ("某香港证监会持牌券商拟为一家新客户开立机构证券账户。最终受益人是一名居住在 FATF「加强监察」名单所列"
         "司法管辖区的个人，其兄弟为该地现任副部长。")
CASE5 = "我们是香港证监会持牌的虚拟资产交易平台。客户要把 50 万 USDT 提到他自己的冷钱包（自托管钱包，不在任何交易所）。"
CHUNKS = {c["chunk_id"]: c["text"] for c in json.loads((BASE / "data/processed/chunks.json").read_text(encoding="utf-8"))}


def rules(ws):
    return sorted({w["rule"] for w in ws})


def para_text(doc, para):
    """Text of the chunk whose ID range covers `para` (e.g. 4.11.7 -> para4.11.7-4.11.9)."""
    k = ar._key(para)
    for cid, text in CHUNKS.items():
        d, _, part = cid.partition("#")
        if d != doc or not part.startswith("para"):
            continue
        lo, _, hi = part[4:].split("_")[0].partition("-")
        if ar._key(lo) <= k <= ar._key(hi or lo):
            return text
    # Some paragraphs were merged into a neighbour's chunk by ingest (12.11.12 sits in
    # chunk para12.11.11): fall back to the chunk whose text starts that paragraph.
    for cid, text in CHUNKS.items():
        if cid.startswith(doc + "#") and f" {para} " in f" {text} ":
            return text
    raise AssertionError(f"{doc} {para} not in corpus")


# --- (A) rule tables are grounded in the corpus -----------------------------------
@pytest.mark.parametrize("doc,paras", ar.PEP_FAMILY_SOURCE.items())
def test_pep_family_quote_in_every_source(doc, paras):
    for p in paras:
        assert ar.PEP_FAMILY_QUOTE in " ".join(para_text(doc, p).split()), (doc, p)


def test_unhosted_scope_quote_in_12_11_3():
    assert ar.UNHOSTED_QUOTE in " ".join(para_text(*ar.UNHOSTED_SOURCE).split())


@pytest.mark.parametrize("para,role_phrase", [(p, v[1]) for p, v in ar.VA_ROLE.items()])
def test_va_role_phrase_in_paragraph(para, role_phrase):
    assert role_phrase in " ".join(para_text("SFC-AML-2023", para).split()), para


# --- (B) R1 PEP family -------------------------------------------------------------
def test_r1_case4_real_row_high():  # outputs/report_case4_..._204703.md
    rep = "| 🔴 高 | 非香港PEP的强化尽职调查 | 最终受益人是其兄弟为现任副部长的个人，明确属于“非香港PEP”。**必须**完成上述三项措施。 | `[SFC-AML-2023#para4.11.12-4.11.13]` |"
    ws = ar.check_pep_family(CASE4, rep)
    assert rules(ws) == ["R1_PEP_FAMILY"] and ws[0]["severity"] == "high"


def test_r1_case4_rerun_conditional_on_wrong_fact_medium():  # report_case4_..._213309.md
    rep = "| 🔴 高 | PEP 强化审查：若最终受益人为其兄弟（现任副部长），则其兄弟可能被认定为 PEP。 | 若是，必须执行三项措施 | `[SFC-AML-2023#para4.11.12]` |"
    ws = ar.check_pep_family(CASE4, rep)
    assert rules(ws) == ["R1_PEP_FAMILY"] and ws[0]["severity"] == "medium"


def test_r1_no_warning_when_definition_cited():
    rep = "| 🟡 中 | PEP 身份待确认 | 兄弟不在家属清单内 | `[SFC-AML-2023#para4.11.7-4.11.9]` |\n若属密切关联人则适用 `[SFC-AML-2023#para4.11.12]`"
    assert ar.check_pep_family(CASE4, rep) == []


def test_r1_no_warning_when_close_associate_discussed():
    rep = "需核实受益人是否为该副部长的密切关联人；如是，适用 para 4.11.12 的措施。"
    assert ar.check_pep_family(CASE4, rep) == []


def test_r1_no_warning_for_in_list_relative():
    sc = "最终受益人的父亲为该国现任部长。"
    assert ar.check_pep_family(sc, "最终受益人属于非香港PEP，必须适用 para 4.11.12。") == []


def test_r1_son_in_law_is_in_list():
    sc = "The beneficial owner is the son-in-law of a serving minister."
    assert ar.check_pep_family(sc, "The owner is a PEP and must follow para 4.11.12.") == []


def test_r1_brother_in_law_is_out_of_list_english():
    sc = "The beneficial owner is the brother-in-law of a serving minister."
    assert rules(ar.check_pep_family(sc, "The owner is a PEP; senior management approval must be obtained (para 4.11.12).")) == ["R1_PEP_FAMILY"]


def test_r1_mixed_language_sibling():
    sc = "UBO 的 sister 是该国 deputy minister。"
    assert rules(ar.check_pep_family(sc, "UBO 属于 PEP，必须获得高级管理层批准 `[SFC-AML-2023#para4.11.12]`")) == ["R1_PEP_FAMILY"]


def test_r1_relative_without_public_role_is_ignored():
    sc = "最终受益人的兄弟是一家私人公司的董事。"
    assert ar.check_pep_family(sc, "属于PEP，必须 para 4.11.12") == []


def test_r1_report_without_pep_measures_is_clean():
    assert ar.check_pep_family(CASE4, "| 🔴 高 | 第三方存款 | 须尽调 | `[SFC-AML-2023#para11.3]` |") == []


def test_r1_scenario_without_relative_is_clean():  # case 6 style: PEP only as a question
    assert ar.check_pep_family("客户为个人投资者。", "客户是否属于PEP？`[SFC-AML-2023#para4.11.12]`") == []


def test_r1_missing_fact_question_not_flagged():  # boundary 1
    rep = "1. 其兄弟是“现任副部长”，以确认是否属于“非香港PEP”及评估其具体风险等级。`[SFC-AML-2023#para4.11.12]`"
    assert ar.check_pep_family(CASE4, rep) == []


def test_r1_question_with_split_citation_not_flagged():  # boundary 1
    rep = "5. **首笔资金的来源？** 请要求提供证明文件。`[SFC-AML-2023#para4.11.12(b), 4.11.13]`"
    assert ar.check_pep_family(CASE4, rep) == []


def test_r1_unrelated_negation_does_not_hide_error():  # boundary 2
    rep = "| 🔴 高 | PEP | 受益人不在香港居住，明确属于非香港PEP，必须审批 | `[SFC-AML-2023#para4.11.12]` |"
    assert rules(ar.check_pep_family(CASE4, rep)) == ["R1_PEP_FAMILY"]


def test_r1_business_partner_is_not_family():  # boundary 4
    sc = "The beneficial owner's business partner is a serving minister."
    assert rules(ar.check_pep_family(sc, "The owner is a PEP and must follow para 4.11.12.")) == ["R1_PEP_FAMILY"]


def test_r1_evidence_note_when_definition_missing():
    rep = "| 🔴 高 | PEP | 明确属于非香港PEP | `[SFC-AML-2023#para4.11.12]` |"
    ws = ar.check_pep_family(CASE4, rep, evidence_ids={"SFC-AML-2023#para4.11.12-4.11.13"})
    assert "4.11.7 不在本次证据中" in ws[0]["message"]


# --- (C) R2 unhosted wallets --------------------------------------------------------
def test_r2_unhosted_with_travel_rule_para_flagged():
    rep = "| 🔴 高 | 提币到自托管钱包 | 须按旅行规则提交信息 | `[SFC-AML-2023#para12.11.15]` |"
    assert rules(ar.check_unhosted_scope(rep)) == ["R2_UNHOSTED"]


def test_r2_case5_real_row_with_12_14_is_clean():  # report_case5: row 2 cites 12.14.2
    rep = "| 🔴 高 | **向非托管钱包（unhosted wallet）转账 50万 USDT（> $8,000）** | 必须获取信息 | `[SFC-AML-2023#para12.14.2 | SFC | AML-Guideline - p.180]` |"
    assert ar.check_unhosted_scope(rep) == []


def test_r2_counterparty_dd_12_13_flagged_english():
    rep = "Withdrawal to the client's self-hosted wallet requires VA transfer counterparty due diligence (para 12.13.3)."
    assert rules(ar.check_unhosted_scope(rep)) == ["R2_UNHOSTED"]


def test_r2_explicit_non_application_is_clean():
    rep = "自托管钱包转账不适用 12.11.15 的机构间要求，应适用 12.14.2。"
    assert ar.check_unhosted_scope(rep) == []


def test_r2_unrelated_negation_does_not_hide_error():  # boundary 2
    rep = "| 🔴 高 | 冷钱包（不在任何交易所）提币 | 须确保信息准确 | `[SFC-AML-2023#para12.11.15]` |"
    assert rules(ar.check_unhosted_scope(rep)) == ["R2_UNHOSTED"]


def test_r2_prose_listing_two_topics_not_merged():  # case 5 section 1 bullet
    rep = "涉及非托管钱包转账的客户信息收集（Para 12.14.2, 12.14.3）、旅行规则下的汇款人信息准确性要求（Para 12.11.15）"
    assert ar.check_unhosted_scope(rep) == []


# --- (D) R3 VA transfer roles -----------------------------------------------------
def test_r3_case5_incoming_with_ordering_para_flagged():  # report_case5 row 1
    rep = "| 🔴 高 | 接收未持牌交易所的转账且缺失汇款人信息 | 不得简单执行 | `[SFC-AML-2023#para12.11.15 | SFC | AML-Guideline - p.168]` |"
    assert rules(ar.check_va_role(rep)) == ["R3_VA_ROLE"]


def test_r3_incoming_with_beneficiary_para_clean():
    rep = "| 🔴 高 | 接收海外交易所转入的 BTC，缺少汇款人信息 | 须按风险处理 | `[SFC-AML-2023#para12.11.22]` |"
    assert ar.check_va_role(rep) == []


def test_r3_outgoing_with_beneficiary_para_flagged():
    rep = "Client withdraws USDT to another exchange; the firm must verify the recipient (para 12.11.21)."
    assert rules(ar.check_va_role(rep)) == ["R3_VA_ROLE"]


def test_r3_mixed_range_not_flagged():
    rep = "接收转账时适用 `[SFC-AML-2023#para12.11.19-12.11.21]`"
    assert ar.check_va_role(rep) == []


def test_r3_role_name_is_not_a_direction():  # boundary 3
    rep = "客户提币到海外交易所时，须确保接收机构（beneficiary institution）收到完整信息（para 12.11.21）。"
    assert rules(ar.check_va_role(rep)) == ["R3_VA_ROLE"]


# --- (E) R4 currency ----------------------------------------------------------------
def test_r4_usd_threshold_flagged():  # report_case5 row 2
    assert rules(ar.check_currency("金额超过8,000美元门槛，无豁免")) == ["R4_CURRENCY"]


def test_r4_dollar_sign_as_in_source_clean():
    assert ar.check_currency("金额不少于 $8,000 时须取得完整信息") == []


def test_r4_english_usd_flagged():
    assert rules(ar.check_currency("Transfers above USD 8,000 need full originator data.")) == ["R4_CURRENCY"]


def test_r1_corporate_title_is_not_public_function():  # boundary 5
    sc = "The beneficial owner's brother is the president of a private company."
    assert ar.check_pep_family(sc, "The owner is a PEP and must follow para 4.11.12.") == []


def test_r1_father_in_law_is_out_of_list():
    sc = "最终受益人的岳父为该国现任部长。"
    assert rules(ar.check_pep_family(sc, "受益人属于PEP，必须适用 para 4.11.12")) == ["R1_PEP_FAMILY"]


def test_r1_explicit_not_pep_is_clean():
    rep = "| 🟡 中 | PEP | 兄弟关系本身不能认定为PEP，须另行核实 | `[SFC-AML-2023#para4.11.12]` |"
    assert ar.check_pep_family(CASE4, rep) == []


def test_r1_synonym_shi_wei_flagged():  # round-2 probe: "视为" without any citation
    assert rules(ar.check_pep_family(CASE4, "| 🔴 高 | 受益人应视为政治人物处理，须高级管理层批准 | - | - |")) == ["R1_PEP_FAMILY"]


# --- (F) parsing and formatting ---------------------------------------------------
def test_cited_ranges_bare_and_chunk_and_lists():
    r = ar.cited_ranges("见 [SFC-AML-2023#para12.11.13-12.11.14] 及 Para 12.14.2, 12.14.3 与第4.11.7段")
    keys = {(lo, hi) for _, lo, hi in r}
    assert ((12, 11, 13), (12, 11, 14)) in keys and ((12, 14, 3), (12, 14, 3)) in keys and ((4, 11, 7), (4, 11, 7)) in keys


def test_format_block_lists_rules_and_disclaimer():
    ws = ar.check_applicability(CASE4, "| 🔴 高 | PEP | 明确属于非香港PEP，必须 | `[SFC-AML-2023#para4.11.12]` |")
    block = ar.format_applicability(ws)
    assert "R1_PEP_FAMILY" in block and "最终判断由合规官作出" in block


def test_format_block_when_nothing_fires():
    assert "未触发" in ar.format_applicability([])
