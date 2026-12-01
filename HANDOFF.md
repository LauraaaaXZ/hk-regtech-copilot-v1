# HANDOFF & 移交记录（hk-regtech-copilot-v1）

- **创建日期**：2026-12-01
- **当前版本**：`V1.0-skeleton`（已内置 3 份公开监管要点样本 + 完整切块/检索/CLI/Streamlit 骨架）
- **可移植性说明**：本文件夹内所有脚本均基于 `Path(__file__).resolve().parent` 解析相对路径，**无任何绝对路径硬编码**。你可以随时将整个 `hk-regtech-copilot-v1` 文件夹复制/移动到 `D:\` 任意目录，或直接 `git init` 推送到 GitHub。

---

## 1. 当前完成状态

| 模块 | 状态 | 说明 |
| :--- | :--- | :--- |
| 目录结构与文档 (`README.md`, `HANDOFF.md`) | ✅ 已完成 | 可直接移交或作为 GitHub 仓库主页 |
| 防幻觉 Prompt (`prompts/`) | ✅ 已完成 | 强制行内引用 + 拒答边界 + 4 段式合规官报告 |
| 数据切块脚本 (`src/ingest.py`) | ✅ 已完成 | 支持 `.pdf`（`pymupdf`）与 `.md`/`.txt`，自动绑定 `manifest.json` 元数据 |
| 中英双语检索 (`src/retriever.py`) | ✅ 已完成 | 纯 Python BM25（支持英文分词 + 中文二字/单字切分，零外部依赖） |
| 命令行运行器 (`src/cli_demo.py`) | ✅ 已完成 | 支持 `dry_run` / `ollama` / `openai_compat` 三种模式并导出 `.md` 报告 |
| 网页演示界面 (`app.py`) | ✅ 已完成 | 需额外 `pip install streamlit` 后运行 `streamlit run app.py` |
| 官方原文语料 | ✅ 已替换（跨境部分除外） | SFC 23EC52 / 26EC22（官网正文 .txt，按段落号切块）+ HKMA 4 份官方 PDF（按页切块），共 103 chunks；旧 SFC/HKMA 摘要移至 `data/archive_summaries/` |
| 跨境通道语料 | ⏳ 仍为摘要 | `03_cross_border_channels_summary.md` 仍是 starter summary，case 2 依赖它；演示时需说明或换成 SAFE/发改委公开原文 |

---

## 2. 正式演示前建议下载放入 `data/raw_docs/` 的 6 份官方公开 PDF

> 下载后放到 `data/raw_docs/`，在 `data/manifest.json` 填入对应文件名与官方 URL，再跑一次 `python src/ingest.py` 即可自动更新索引。

1. **SFC** — *Circular on intermediaries engaging in tokenised securities-related activities*（香港证监会：中介人从事代币化证券相关活动通函）
2. **SFC** — *Circular on tokenisation of SFC-authorised investment products*（香港证监会：证监会认可投资产品代币化通函）
3. **HKMA** — *Sale and distribution of tokenised products*（香港金管局：代币化产品销售及分销指引）
4. **HKMA** — *Stablecoin Issuer Regulatory Regime / Sandbox Guidelines*（香港金管局：稳定币发行人监管制度要点）
5. **HKMA** — *Consumer Protection in respect of Use of Generative Artificial Intelligence*（香港金管局：银行使用生成式人工智能的消费者保护指引）
6. **公开跨境通道法规摘要** — 内地 ODI / QDLP / QDIE 与个人外汇限额公开法规要点（保持 100% 公开信息，不涉任何过往项目敏感数据）

---

## 3. 移交/迁移检查清单（Move Checklist）
- [ ] 确认 `outputs/` 中没有误存任何非公开客户信息。
- [ ] 确认没有把任何 API Key 写进代码或配置文件（API Key 仅通过环境变量 `OPENAI_API_KEY` 读取）。
- [ ] 迁移到新目录后，执行一次 `python src/ingest.py` 与 `python src/cli_demo.py --case 1 --mode dry_run` 确认绿灯。

---

## 4. 变更日志（Log）
- `2026-12-02`：默认检索改为 `routed_sections_rerank`（在精排前，LLM 按指引小节标题挑选相关小节并补入候选；每份新报告约 4 次 gateway 调用）。case 3 标准答案 v2：新增反洗钱指引 4.15.1–4.15.2（外包尽调须在机构控制下）为必须项。评估（k=10，三个 case 合计必须项）：原单条 BM25 2/21 → routed 11/21 → rerank 13/21 → 默认 18/21。
- `2026-12-02`：报告流程默认检索改为 `routed_rerank`（粗筛 top-30 后 LLM 精排；`routed` 为不含精排的版本）；此前为 `routed`（规则判定机构监管者并对另一监管者文件降分 ×0.3 → gateway LLM 生成英文检索问题 → RRF 融合），top_k 6→10；gateway 失败自动退回 BM25 并在报告中注明；hkubs_gateway 模式下 prompt 限制在 30,000 字符内（gateway 上限 32,000）。`--retrieval baseline` 可切回旧检索。评估：三个 case 合计 must 命中 2/20（原单条 BM25）→ 11/20（k=10）。
- `2026-12-02`：新增 SFC 反洗钱指引、操守准则、HKMA AML-2、SFC 24EC55；新增 case 4（纯 AML/KYC）；评估脚本 `src/eval_retrieval.py` 与标准答案 `data/eval/gold_answers.json`；设计决策记录见 `LEARNING_LOG.md`。
- `2026-12-01`：换入 SFC/HKMA 官方原文（含 HKMA 2026-10 AI 监管指引）；检索改为按子句保底召回 + 补充 SFC 术语同义词（零售→public）+ 脚注降权；默认 top_k 4→6。
- `2026-12-01`：初始化 `hk-regtech-copilot-v1` 完整可移植骨架，内置 3 份公开要点样本与 3 个测试场景，完成冒烟测试。
