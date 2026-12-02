# HK RegTech Copilot V1 — 香港跨境金融 / RWA 合规条文 AI 核查助手

> **定位**：面向香港 RegTech / RWA / 跨境金融科技场景的 **可溯源、防幻觉合规初筛 V1 Demo**。  
> **设计原则**：`No Citation, No Claim`（无原文条款出处不输出）、零硬编码路径（整包文件夹可随时移交或上传 GitHub）、零重型依赖（Python 3.13 + `pymupdf` + `requests` 开箱即跑）。

---

## 目录结构（完全自包含，可整包迁移）

```text
hk-regtech-copilot-v1/
├── README.md                  # 项目说明、工作流与 90 秒演示指南
├── HANDOFF.md                 # 移交记录、状态清单与待替换官方 PDF 清单
├── requirements.txt           # 极简依赖（核心 0 新增安装，UI 可选 streamlit）
├── app.py                     # Streamlit 单页交互 Demo（可选安装 streamlit 后运行）
├── prompts/
│   ├── compliance_system.md   # 防幻觉、强制溯源 System Prompt
│   └── compliance_user.md     # 动态拼装条款与场景的 User Prompt 模板
├── data/
│   ├── manifest.json          # 监管文件元数据台账（机构/文号/日期/URL）
│   ├── test_cases.json        # 3 个预设高频香港金融合规测试场景
│   ├── raw_docs/              # 放入公开 HKMA/SFC PDF 或 .md/.txt 原文
│   └── processed/             # 自动生成的 chunks.json（带条款级元数据）
├── src/
│   ├── ingest.py              # PDF/MD 切块与元数据绑定脚本
│   ├── retriever.py           # 纯 Python 中英双语 BM25 条款检索器
│   ├── analyzer.py            # 检索 + Prompt 拼装 + 多后端调用（dry_run / ollama / openai_compat）
│   └── cli_demo.py            # 零依赖命令行演示与报告导出工具
└── outputs/                   # 自动保存的合规初筛报告 (.md)
```

---

## 推荐 4 步工作流（从 0 到 90 秒演示）

1. **Collect（收集公开语料）**：从 HKMA / SFC 官网下载 5–6 份公开 PDF 放入 `data/raw_docs/`，在 `data/manifest.json` 登记元数据。（*注：仓库已内置 3 份公开要点样本，第 0 天即可跑通全流程*）
2. **Ingest（一键切块索引）**：
   ```powershell
   python src/ingest.py
   ```
3. **Evaluate（跑 3 个预设场景检验）**：
   * 离线检索与 Prompt 校验（零模型依赖）：
     ```powershell
     python src/cli_demo.py --case 1 --mode dry_run
     ```
   * 使用本地免费 Ollama（默认 `qwen3:4b`，需本机已启动 Ollama）：
     ```powershell
     python src/cli_demo.py --case 1 --mode ollama --model qwen3:4b
     ```
4. **Ship（网页界面演示 + 录屏）**：
   ```powershell
   pip install streamlit
   streamlit run app.py
   ```

---

## 90 秒向香港初创老板演示的话术节奏
1. **前 20 秒（痛点）**：展示一个真实业务场景（如“代币化美债基金拟面向 PI 及零售销售 + 内部用 LLM 做尽调”）。
2. **中间 40 秒（核心差异）**：点击生成，重点指给对方看两件事——**① 每条红线强制附带 `[Chunk ID | 机构 | 文件-页码]` 原文溯源**；**② 知识库未覆盖项明确拒答，不编造法条**。
3. **后 30 秒（合规官视角）**：展示“缺失信息与待反问业务方清单（Missing Facts）”，说明这不只是套壳问答，而是按真实 Compliance Officer 工作流设计的初筛工具。

---

## Authorship, Data Sources & Disclaimer
- **Original Prototype**: Built as an independent, original Proof-of-Concept prototype (developed with AI-assisted coding); problem framing, regulatory mapping, bilingual retrieval design, citation verification rules, and evaluation cases were designed and tested by the author.
- **Data Sources**: Built strictly on publicly available regulatory circulars and guidelines issued by the Hong Kong Monetary Authority (HKMA) and the Securities and Futures Commission (SFC), with inline citations to official source documents.
- **Disclaimer**: For technical demonstration and educational purposes only. Outputs do not constitute legal, regulatory, or compliance advice.
