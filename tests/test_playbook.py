"""Unit tests for src/playbook.py (offline, no LLM, no network).

Groups: (A) every anchor quote is verbatim in the official corpus; (B) preset cases 4-6
produce the expected actions; (C) negatives and known boundaries; (D) intake; (E) build
mechanics (retrieved flags, unverified anchors, caveats); (F) end-to-end dry_run with
offline retrieval through analyzer.analyze_scenario.
"""
import json
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "src"))
import playbook as pb  # noqa: E402

CASES = {c["id"]: c["scenario"] for c in json.loads((BASE / "data/test_cases.json").read_text(encoding="utf-8"))}
CORPUS = pb.load_corpus()


def action_ids(book):
    return {it["id"] for items in book["phases"].values() for it in items}


def human_ids(book):
    return {h["id"] for h in book["human_checks"]}


# --- (A) anchors are real -----------------------------------------------------------
ALL_ANCHORS = [(a.id, x) for a in pb.ACTIONS for x in a.anchors] + [(h.id, x) for h in pb.HUMAN_CHECKS for x in h.anchors]


@pytest.mark.parametrize("owner,anchor", ALL_ANCHORS, ids=[f"{o}:{a.para}" for o, a in ALL_ANCHORS])
def test_anchor_quote_is_verbatim_in_corpus(owner, anchor):
    assert anchor.chunk_id in CORPUS, f"{owner}: chunk {anchor.chunk_id} not in chunks.json"
    assert pb.verify_anchor(anchor, CORPUS), f"{owner}: quote not found in {anchor.chunk_id}"


def test_corpus_is_the_full_index():
    assert len(CORPUS) == 839


def test_action_ids_unique_and_phases_valid():
    ids = [a.id for a in pb.ACTIONS]
    assert len(ids) == len(set(ids))
    assert {a.phase for a in pb.ACTIONS} <= set(pb.PHASES)


# --- (B) preset cases -----------------------------------------------------------------
def test_case6_tipping_off_month_end_third_party():
    book = pb.build_playbook(CASES[6], firm_regulator="SFC")
    assert {"tipping_off_risk", "delayed_reporting", "unusual_pattern", "third_party_funds",
            "staff_suspicion"} <= set(book["signals"])
    assert "new_onboarding" not in book["signals"]  # "开户五年" is an existing client
    assert {"S1_NO_TIPPING_OFF", "S2_HOLD_THIRD_PARTY", "F2_THIRD_PARTY_REASON", "F3_TRANSACTION_PURPOSE",
            "E1_INTERNAL_REPORT_NOW", "E2_NO_MONTH_END_WAIT", "E6_URGENT_STR_FLAG"} <= action_ids(book)
    assert "E1B_MLRO_ASSESS" not in action_ids(book)
    assert {"H1_SUSPICION_DECISION", "H4_EXPLANATION"} <= human_ids(book)


def test_case5_unhosted_out_and_missing_originator_in():
    book = pb.build_playbook(CASES[5], firm_regulator="SFC")
    assert {"unhosted_outgoing", "va_missing_originator", "urgency"} <= set(book["signals"])
    assert "new_onboarding" not in book["signals"]  # "已开户"
    assert {"S4_HOLD_UNHOSTED_OUT", "S5_HOLD_INCOMING_VA", "F6_WALLET_OWNERSHIP",
            "F7_MISSING_ORIGINATOR"} <= action_ids(book)
    assert "S6_NO_ACCOUNT_BEFORE_VERIFICATION" not in action_ids(book)


def test_case4_sibling_is_not_pep_family():
    book = pb.build_playbook(CASES[4], firm_regulator="SFC")
    assert "pep_relative_outside_list" in book["signals"]
    assert "pep_family" not in book["signals"]
    ids = action_ids(book)
    assert {"S3_NO_RELATIONSHIP_WITHOUT_CDD", "S6_NO_ACCOUNT_BEFORE_VERIFICATION", "F1_OWNERSHIP_CHART",
            "F5_CLOSE_ASSOCIATE_FACTS", "E3_ASSESS_CDD_FAILURE", "E4_HIGH_RISK_SENIOR_APPROVAL"} <= ids
    # A brother is outside the 4.11.7(b) list: no PEP measures as if confirmed.
    assert not {"F4_SOURCE_OF_WEALTH", "E5_PEP_SENIOR_APPROVAL"} & ids
    assert {"H2_CLOSE_ASSOCIATE", "H3_PEP_SENIORITY", "H5_FATF_LIST"} <= human_ids(book)


def test_pep_family_in_list_triggers_pep_measures():
    book = pb.build_playbook("新客户的最终受益人是某国现任部长的配偶。")
    assert "pep_family" in book["signals"]
    assert {"F4_SOURCE_OF_WEALTH", "E5_PEP_SENIOR_APPROVAL"} <= action_ids(book)


# --- (C) negatives and boundaries ---------------------------------------------------
def test_benign_scenario_yields_no_actions_but_says_so():
    book = pb.build_playbook("我们是香港证监会持牌法团。客户每月定期认购同一只基金，资金来自本人名下银行账户。")
    assert action_ids(book) == set()
    md = pb.playbook_markdown(book)
    assert md.count(pb.HUMAN_TAG) >= 3  # every empty phase is labelled, not silent
    assert any("≠ 没有义务" in c for c in book["caveats"])


def test_red_flag_without_suspicion_goes_to_mlro_assessment_not_report_now():
    book = pb.build_playbook("客户最近两周分 9 次赎回，每次略低于 12 万港元。")
    ids = action_ids(book)
    assert "E1B_MLRO_ASSESS" in ids and "E1_INTERNAL_REPORT_NOW" not in ids


def test_outgoing_unhosted_only_in_wallet_sentence():
    # Withdrawal and wallet in different sentences; the wallet sentence is incoming.
    book = pb.build_playbook("客户从冷钱包转入 1 BTC。另外客户要求赎回基金。")
    assert "unhosted_wallet" in book["signals"]
    assert "unhosted_outgoing" not in book["signals"]


def test_english_scenario_detects_tipping_off():
    book = pb.build_playbook("The RM wants to tell the client that we may report this to the police.")
    assert "S1_NO_TIPPING_OFF" in action_ids(book)


def test_known_limit_negated_tipping_off_still_fires():
    """Keyword detectors do not parse negation. Pinned so the limit stays visible
    (RED_TEAM_REVIEW.md); flip this test if negation handling is added."""
    book = pb.build_playbook("客户经理不会告诉客户我们可能上报。")
    assert "tipping_off_risk" in book["signals"]


def test_no_score_anywhere_in_output():
    book = pb.build_playbook(CASES[6])
    blob = json.dumps({k: v for k, v in book.items() if k != "signals"}, ensure_ascii=False) + pb.playbook_markdown(book)
    for bad in ("risk_score", "风险分数", "/100", "评分"):
        assert bad not in blob


def test_no_clock_timings_invented():
    text = pb.playbook_markdown(pb.build_playbook(CASES[6])) + "".join(pb.PHASES.values())
    assert "0-1" not in text and "0–1" not in text and "小时" not in text


# --- (D) intake -----------------------------------------------------------------------
def test_compose_skips_blank_answers_and_names_firm():
    s = pb.compose_scenario("sfc_vatp", "  ", "客户要把 50 万 USDT 提到冷钱包。", "")
    assert s.startswith("我们是香港证监会持牌的虚拟资产交易平台")
    assert "资金/虚拟资产流向：客户要把 50 万 USDT 提到冷钱包。" in s
    assert "客户与股权结构" not in s and "红旗" not in s


def test_intake_gaps_name_each_blank():
    assert len(pb.intake_gaps("", "", "")) == 3
    assert pb.intake_gaps("a", "b", "c") == []
    assert "①" in pb.intake_gaps("", "b", "c")[0]


@pytest.mark.parametrize("idx,expected", [
    (0, {"complex_ownership", "cdd_refusal", "new_onboarding"}),
    (1, {"third_party_funds", "unhosted_outgoing"}),
    (2, {"unusual_pattern", "tipping_off_risk", "delayed_reporting"}),
])
def test_intake_examples_trigger_what_they_teach(idx, expected):
    example = pb.INTAKE_QUESTIONS[idx][2].removeprefix("例：")
    assert expected <= set(pb.detect_signals(example))


def test_composed_guided_scenario_routes_to_sfc():
    from routing import detect_firm_regulator

    for firm, want in (("sfc_lc", "SFC"), ("sfc_vatp", "SFC"), ("hkma_ai", "HKMA")):
        assert detect_firm_regulator(pb.compose_scenario(firm, "x", "y", "z")) == want


# --- (E) build mechanics ------------------------------------------------------------
def test_retrieved_flag_marks_only_retrieved_chunks():
    book = pb.build_playbook(CASES[6], retrieved_chunks=[{"chunk_id": "SFC-AML-2023#para7.4-7.6"}])
    s1 = next(it for it in book["phases"]["STOP"] if it["id"] == "S1_NO_TIPPING_OFF")
    flags = {a["chunk_id"]: a["retrieved"] for a in s1["anchors"]}
    assert flags == {"SFC-AML-2023#para7.4-7.6": True, "SFC-AML-2023#para5.13-5.16": False}


def test_other_retrieved_excludes_chunks_used_by_actions():
    chunks = [{"chunk_id": "SFC-AML-2023#para7.4-7.6"}, {"chunk_id": "HKMA-X#para1"}]
    book = pb.build_playbook(CASES[6], retrieved_chunks=chunks)
    assert [c["chunk_id"] for c in book["other_retrieved"]] == ["HKMA-X#para1"]


def test_unverifiable_anchor_hides_action():
    corpus = dict(CORPUS)
    corpus["SFC-AML-2023#para7.4-7.6"] = "tampered"
    book = pb.build_playbook(CASES[6], corpus=corpus)
    assert "S1_NO_TIPPING_OFF" in book["unverified_actions"]
    assert "S1_NO_TIPPING_OFF" not in action_ids(book)


def test_caveats_track_llm_and_regulator():
    assert any(pb.HUMAN_TAG in c for c in pb.build_playbook(CASES[6], llm_used=False)["caveats"])
    assert not any(pb.HUMAN_TAG in c for c in pb.build_playbook(CASES[6], llm_used=True)["caveats"])
    assert any("金管局" in c for c in pb.build_playbook(CASES[6], firm_regulator="HKMA")["caveats"])
    assert any("没有说明" in c for c in pb.build_playbook(CASES[6], firm_regulator=None)["caveats"])


def test_markdown_lists_quotes_and_human_section():
    md = pb.playbook_markdown(pb.build_playbook(CASES[6], firm_regulator="SFC"))
    assert "非 LLM 输出" in md
    assert "all internal reports must reach the MLRO without undue delay" in md
    assert f"④ 必须由人判断的事项 {pb.HUMAN_TAG}" in md


# --- (F) end-to-end, offline ---------------------------------------------------------
def test_dry_run_offline_end_to_end_case6():
    from analyzer import analyze_scenario

    res = analyze_scenario(CASES[6], top_k=10, mode="dry_run", offline_retrieval=True)
    assert res["model"] == "none" and res["citation_check"] is None
    assert res["retrieved_chunks"], "retrieval returned nothing"
    assert all(c["chunk_id"] in CORPUS for c in res["retrieved_chunks"])  # zero fabricated clauses
    book = pb.build_playbook(CASES[6], res["retrieved_chunks"], res["retrieval_info"]["firm_regulator"])
    assert res["retrieval_info"]["firm_regulator"] == "SFC"
    assert "S1_NO_TIPPING_OFF" in action_ids(book)
    assert book["unverified_actions"] == []
