"""Streamlit UI for HK RegTech Copilot V1: 3-step guided screening.

Step 1  guided intake (preset case or three plain-language questions -> editable scenario)
Step 2  real retrieval over data/processed/chunks.json (+ LLM report and applicability
        guard when a live backend is chosen)
Step 3  Action-First Operational Playbook from src/playbook.py (deterministic rules,
        every action anchored to a verbatim corpus quote)

No risk scores are computed or shown anywhere: nothing in the corpus defines one.

Run with:
    pip install streamlit
    streamlit run app.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import streamlit as st

BASE_DIR = Path(__file__).resolve().parent
SRC_DIR = BASE_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from analyzer import analyze_scenario  # noqa: E402
from ingest import run_ingest  # noqa: E402
from playbook import (  # noqa: E402
    FIRM_TYPES, HUMAN_TAG, INTAKE_QUESTIONS, PHASES, build_playbook, compose_scenario,
    intake_gaps, playbook_markdown,
)

TEST_CASES_PATH = BASE_DIR / "data" / "test_cases.json"
CHUNKS_PATH = BASE_DIR / "data" / "processed" / "chunks.json"
PRESET_IDS = (4, 5, 6)  # pure AML/KYC/VATP cases; case 2 runs on an AI summary, excluded

st.set_page_config(page_title="HK RegTech Copilot V1", page_icon="🛡️", layout="wide")
st.title("🛡️ HK RegTech Copilot V1 — 香港 AML/KYC 初筛与操作手册")
st.caption("No Citation, No Claim · 检索官方 SFC/HKMA 条文；操作手册由确定性规则生成，每一步附原文引文。不输出风险分数。")

# --- Sidebar: backend ---------------------------------------------------------------
with st.sidebar:
    st.header("运行配置")
    mode = st.selectbox(
        "报告生成后端", ["dry_run", "hkubs_gateway", "ollama", "openai_compat"], index=0,
        help="dry_run：不调用任何 LLM，只做检索 + 确定性操作手册。其他选项会额外生成 LLM 报告。",
    )
    if mode == "hkubs_gateway":
        model = st.selectbox("模型", ["qwen3.8-max", "DeepSeek-V4-Flash", "gpt-5.6-luna-1", "(自动检测)"])
        model = "" if model.startswith("(") else model
    elif mode == "dry_run":
        model = ""
    else:
        model = st.text_input("模型名称", value="qwen3:4b" if mode == "ollama" else "gpt-4o-mini")
    offline_retrieval = st.checkbox(
        "检索只用缓存，不调用 gateway", value=(mode == "dry_run"),
        help="开启：预设案例走缓存的完整检索；新场景退回单条 BM25（会注明原因）。关闭：新场景会调用 gateway 改写查询与精排。",
    )
    top_k = st.slider("检索条款数 (Top-K)", 2, 15, 10)
    st.divider()
    if st.button("🔄 重新索引 data/raw_docs/"):
        st.success(f"索引完成，共 {len(run_ingest())} 条条款块。")

if not CHUNKS_PATH.exists():
    st.error("缺少 `data/processed/chunks.json`，请先点击左侧「重新索引」。")
    st.stop()

# --- Step 1: intake -------------------------------------------------------------------
st.header("第 1 步 · 描述业务场景")
cases = {c["id"]: c for c in json.loads(TEST_CASES_PATH.read_text(encoding="utf-8"))}
source = st.radio("怎么开始？", ["选一个预设案例", "按三个问题引导填写"], horizontal=True)

if source == "选一个预设案例":
    labels = {f"案例 {i}：{cases[i]['title']}": i for i in PRESET_IDS if i in cases}
    pick = st.selectbox("预设案例（真实测试集；5、6 为留出集）", list(labels))
    if st.session_state.get("_preset") != pick:  # load once per selection, keep user edits
        st.session_state["_preset"] = pick
        st.session_state["scenario_box"] = cases[labels[pick]]["scenario"]
else:
    st.session_state["_preset"] = None
    firm = st.selectbox("你的机构类型", list(FIRM_TYPES), format_func=FIRM_TYPES.get)
    answers = []
    for label, why, example in INTAKE_QUESTIONS:
        answers.append(st.text_area(label, placeholder=example, help=why, height=80, key=f"q_{label}"))
        st.caption(f"为什么问：{why}")
    if st.button("组装成场景 ↓"):
        st.session_state["scenario_box"] = compose_scenario(firm, *answers)
    for gap in intake_gaps(*answers):
        st.info(gap)

scenario = st.text_area("场景（可直接编辑）", key="scenario_box", height=140)

# --- Step 2: retrieval (+ LLM report) -----------------------------------------------
st.header("第 2 步 · 检索官方条文" + ("" if mode == "dry_run" else " + LLM 报告"))
if mode == "dry_run":
    st.info("当前为 dry_run：**不调用 LLM**。第 3 步的操作手册由规则生成；检索到但未被任何动作引用的条款需要人工阅读。")
else:
    st.warning(f"当前后端 `{mode}`：LLM 报告是模型输出，可能出错；程序会在报告末尾自动核对引用与适用性。")

if st.button("🚀 运行", type="primary"):
    if not scenario.strip():
        st.error("场景为空。")
    else:
        with st.spinner("检索中…"):
            try:
                st.session_state["result"] = analyze_scenario(
                    scenario=scenario.strip(), top_k=top_k, mode=mode, model=model,
                    offline_retrieval=offline_retrieval)
                st.session_state["result_scenario"] = scenario.strip()
            except Exception as exc:  # noqa: BLE001 - show the real error, never a fake result
                st.session_state.pop("result", None)
                st.error(f"运行失败（未生成任何结果）：{type(exc).__name__}: {exc}")

res = st.session_state.get("result")
if not res:
    st.stop()
if res["scenario"] != scenario.strip():
    st.warning("场景已修改，下方结果对应的是上一次运行的场景。请重新点「运行」。")

info = res["retrieval_info"]
c1, c2, c3 = st.columns(3)
c1.metric("检索到的条款", len(res["retrieved_chunks"]))
c2.metric("判定的机构监管者", info.get("firm_regulator") or "未说明")
c3.metric("LLM", "未调用" if res["mode"] == "dry_run" else res["model"])
st.caption(f"检索策略：`{info.get('strategy')}`" + (f" · 退回原因：`{info['fallback_reason']}`"
                                                     if info.get("fallback_reason") else ""))

if res["mode"] == "dry_run":
    st.caption("适用性检查（R1–R4）检查的是 LLM 报告的措辞；dry_run 没有报告，所以本次未运行。"
               "其中 R1 的 PEP 家属清单已用于第 3 步的信号识别。")
else:
    warns = info.get("applicability_warnings")
    if info.get("applicability_error"):
        st.error(f"适用性检查未能运行：{info['applicability_error']}")
    elif warns:
        st.error(f"适用性检查对 LLM 报告触发 {len(warns)} 条提示（见报告末尾）。")
    else:
        st.success("适用性检查（R1–R4）未触发；未覆盖的适用性问题仍需人工复核。")

with st.expander(f"📎 检索到的原文条款（{len(res['retrieved_chunks'])}）"):
    for c in res["retrieved_chunks"]:
        st.markdown(f"**`{c['chunk_id']}`** · {c['regulator']} · {c['doc_name']} — {c['section_or_page']}")
        st.caption(c["text"][:600] + ("…" if len(c["text"]) > 600 else ""))
with st.expander("📋 LLM 报告" if res["mode"] != "dry_run" else "📋 检索预览报告（dry_run，非 LLM）"):
    st.markdown(res["report_markdown"])

# --- Step 3: playbook ----------------------------------------------------------------
st.header("第 3 步 · 操作手册（Action-First SOP）")
st.caption("由确定性规则生成，不是 LLM 输出。每条动作附 SFC AML/CFT 指引原文引文；"
           "✅ = 本次检索命中该段，⚪ = 本次未检索到（引文仍来自官方语料，已逐字核对）。")
pb = build_playbook(res["scenario"], res["retrieved_chunks"], info.get("firm_regulator"),
                    llm_used=res["mode"] != "dry_run")

if pb["signals"]:
    st.markdown("**识别到的信号**（关键词规则，附场景原文）：")
    for sig in pb["signals"].values():
        st.markdown(f"- {sig.label}：「{'」「'.join(sig.evidence)}」")
else:
    st.warning("没有识别到任何信号。这不代表没有义务，只代表规则没覆盖这个场景。")

for phase, title in PHASES.items():
    st.subheader(title)
    items = pb["phases"][phase]
    if not items:
        st.caption(f"未识别到确定性动作 {HUMAN_TAG}")
    for i, it in enumerate(items, 1):
        st.markdown(f"**{i}. {it['text']}**")
        for a in it["anchors"]:
            mark = "✅" if a["retrieved"] else "⚪"
            st.caption(f"{mark} `{a['chunk_id']}` 第 {a['para']} 段：“{a['quote']}”")
        if it["note"]:
            st.caption(f"⚠️ {it['note']}")

st.subheader(f"④ 必须由人判断的事项 {HUMAN_TAG}")
if not pb["human_checks"]:
    st.caption("规则未列出；不代表无需人工判断。")
for h in pb["human_checks"]:
    st.markdown(f"- **{h['question']}** —— {h['why']}")

if pb["unverified_actions"]:
    st.error(f"以下动作的引文在语料中找不到，已隐藏：{pb['unverified_actions']}")
for cav in pb["caveats"]:
    st.caption(f"ℹ️ {cav}")

if pb["other_retrieved"]:
    with st.expander(f"检索到但未被任何动作引用的条款（{len(pb['other_retrieved'])}）{HUMAN_TAG}"):
        for c in pb["other_retrieved"]:
            st.markdown(f"- `{c['chunk_id']}` {c['section_or_page']}")

with st.expander("📄 复制版（邮件 / 案件记录）"):
    st.code(playbook_markdown(pb), language="markdown")
