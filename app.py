"""Streamlit single-page Demo UI for HK RegTech Copilot V1.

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

TEST_CASES_PATH = BASE_DIR / "data" / "test_cases.json"
CHUNKS_PATH = BASE_DIR / "data" / "processed" / "chunks.json"

st.set_page_config(
    page_title="HK RegTech Copilot V1",
    page_icon="🛡️",
    layout="wide",
)

st.title("🛡️ HK RegTech Copilot V1 — 香港跨境金融 / RWA 合规初筛助手")
st.caption("No Citation, No Claim · 基于公开 HKMA / SFC / 跨境监管条款的可溯源防幻觉初筛 Demo")

with st.sidebar:
    st.header("运行配置")
    mode = st.selectbox(
        "推理后端",
        options=["hkubs_gateway", "dry_run", "ollama", "openai_compat"],
        index=0,
        help="hkubs_gateway: 港大商学院 GenAI Gateway (hkubs-genai SDK) | dry_run: 离线检索校验 | ollama: 本地免费模型",
    )
    if mode == "hkubs_gateway":
        model_choice = st.selectbox(
            "选择 MAIB7005 课程模型",
            options=[
                "qwen3.8-max",
                "DeepSeek-V4-Flash",
                "gpt-5.6-luna-1",
                "gpt-5.6-sol-1",
                "gpt-5.6-terra-1",
                "(自动检测首个可用模型)",
            ],
            index=0,
            help="中英文香港监管条文推荐 qwen3.8-max 或 DeepSeek-V4-Flash；gpt-5.6 系列已自动避开调参限制",
        )
        model = "" if model_choice.startswith("(") else model_choice
    else:
        default_model = "qwen3:4b" if mode == "ollama" else "gpt-4o-mini"
        model = st.text_input("模型名称", value=default_model)
    top_k = st.slider("检索条款数 (Top-K)", min_value=2, max_value=15, value=10)
    reg_options = ["SFC", "HKMA", "Cross-Border / Public"]
    selected_regs = st.multiselect("限定监管机构（留空=全部）", options=reg_options, default=[])

    st.divider()
    if st.button("🔄 重新索引 data/raw_docs/"):
        chunks = run_ingest()
        st.success(f"索引完成，共 {len(chunks)} 条监管条款块。")

if not CHUNKS_PATH.exists():
    st.warning("尚未生成索引文件 `data/processed/chunks.json`，请点击左侧「重新索引」按钮。")

cases = json.loads(TEST_CASES_PATH.read_text(encoding="utf-8"))
# Case 2 still runs on an AI-written summary (README): label it so nobody demos it unaware.
case_labels = ["自定义场景"] + [
    f"案例 {c['id']}：{c['title']}" + ("（⚠️ 语料为 AI 摘要，非官方原文）" if c["id"] == 2 else "")
    for c in cases
]
chosen = st.selectbox("选择预设香港业务场景（或自定义输入）", options=case_labels, index=1)

default_text = ""
if chosen != "自定义场景":
    idx = case_labels.index(chosen) - 1
    default_text = cases[idx]["scenario"]

scenario = st.text_area("待初筛业务场景描述", value=default_text, height=130)

if st.button("🚀 生成可溯源合规初筛报告", type="primary"):
    if not scenario.strip():
        st.error("请输入业务场景描述。")
    else:
        with st.spinner("正在检索监管条款并生成初筛报告..."):
            try:
                res = analyze_scenario(
                    scenario=scenario.strip(),
                    top_k=top_k,
                    mode=mode,
                    model=model,
                    regulator_filter=selected_regs or None,
                )
            except Exception as exc:
                st.error(f"运行失败：{exc}")
            else:
                col_report, col_refs = st.columns([3, 2])
                with col_report:
                    st.subheader("📋 合规初筛报告")
                    st.markdown(res["report_markdown"])
                with col_refs:
                    st.subheader(f"📎 命中的监管原文片段 ({len(res['retrieved_chunks'])})")
                    for c in res["retrieved_chunks"]:
                        with st.expander(
                            f"[{c['chunk_id']}] {c['regulator']} · {c['section_or_page']} (score={c.get('score', '-')})",
                            expanded=True,
                        ):
                            st.caption(f"文件：{c['doc_name']} | 日期：{c.get('effective_date', 'N/A')}")
                            st.write(c["text"])
                            if c.get("source_url"):
                                st.markdown(f"[官方来源入口]({c['source_url']})")
