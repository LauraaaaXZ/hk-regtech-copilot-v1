# HANDOFF & 移交记录（hk-regtech-copilot-v1）

- **创建日期**：2026-12-01
- **当前版本**：V1 原型（11 份 SFC/HKMA 官方原文 + 1 份跨境摘要，839 chunks；检索、报告、引用核验、离线评估均可运行）
- **可移植性说明**：本文件夹内所有脚本均基于 `Path(__file__).resolve().parent` 解析相对路径，**无任何绝对路径硬编码**。你可以随时将整个 `hk-regtech-copilot-v1` 文件夹复制/移动到 `D:\` 任意目录，或直接 `git init` 推送到 GitHub。

---

## 0. 交接快照（每次换模型 / 结束工作前更新这一节）

> 规则：任何模型开工前先读这一节；收工前改写这一节，并在第 4 节变更日志加一行（日期 + 做了什么 + 用的哪个模型/工具）。

- **最后更新**：2026-12-12，Claude Code（Opus 5.5）。体检报告见 `PROJECT_AUDIT_AND_PORTFOLIO.md`
- **现在做到哪里**：12/3 完成留出测试 case 5–6（检索必须项 4/9，对比调参用的 case 1、3、4 为 18/21；两份报告虚构引用均为 0），LLM 步骤已缓存，可离线复现评估。12/12 收尾：引用核验接入主流程（`src/citations.py`，报告末尾自动输出核验统计）；新增离线回归测试 `tests/test_eval_regression.py`（锁定 18/21、4/9，并校验缓存未被改写）；case 6 报告样例放入 `docs/examples/`；README 措辞修正；`hkubs-genai` 改为可选依赖。12/12 的改动**尚未提交**。
- **做过的关键决定**：
  - 默认检索 = `routed_sections_rerank`（理由与数据见第 4 节和 `LEARNING_LOG.md`）
  - case 5–6 在跑之前先冻结标准答案，作为留出集，**不再按它们调参**，否则成绩就不是诚实的泛化成绩
- **未解决 / 待确认**：
  - 12/4 有一个对话在做「用户亲手搭 case 7」，但仓库里**没有 case 7**（`data/test_cases.json` 只有 1–6）：要么没做完，要么没存。需要你确认。
  - 12/4「文件和任务审查」对话还在等你回复。
  - 跨境通道语料仍是摘要（见第 1 节）。
- **下一步（建议，待你确认）**：提交 12/12 的改动；决定 case 7 是否继续；再看是否补跨境通道官方原文。Streamlit 页面尚未在浏览器里实测。

---

## 1. 当前完成状态

| 模块 | 状态 | 说明 |
| :--- | :--- | :--- |
| 目录结构与文档 (`README.md`, `HANDOFF.md`) | ✅ 已完成 | 可直接移交或作为 GitHub 仓库主页 |
| 防幻觉 Prompt (`prompts/`) | ✅ 已完成 | 强制行内引用 + 拒答边界 + 4 段式合规官报告 |
| 数据切块脚本 (`src/ingest.py`) | ✅ 已完成 | 支持 `.pdf`（`pymupdf`）与 `.md`/`.txt`，自动绑定 `manifest.json` 元数据 |
| 中英双语检索 (`src/retriever.py`) | ✅ 已完成 | 纯 Python BM25（支持英文分词 + 中文二字/单字切分，零外部依赖） |
| 命令行运行器 (`src/cli_demo.py`) | ✅ 已完成 | 支持 `dry_run` / `hkubs_gateway` / `ollama` / `openai_compat` 四种模式并导出 `.md` 报告 |
| 检索管线 | ✅ 已完成 | 默认 `routed_sections_rerank`：监管者路由 → LLM 改写 + RRF → 按标题选节 → LLM 精排 |
| 引用核验 (`src/citations.py`) | ✅ 已完成（12/12） | 非 dry_run 报告末尾自动列出：引用数、不在证据中的引用、引用另一监管者文件数 |
| 评估与回归测试 | ✅ 已完成 | `src/eval_retrieval.py` + `tests/test_eval_regression.py`（离线） |
| 网页演示界面 (`app.py`) | ✅ 已完成 | 需额外 `pip install streamlit` 后运行 `streamlit run app.py` |
| 官方原文语料 | ✅ 已替换（跨境部分除外） | SFC 6 份 + HKMA 5 份官方文件（见 `data/manifest.json`），主要按官方段落号切块，共 839 chunks；旧 SFC/HKMA 摘要移至 `data/archive_summaries/` |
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
- `2026-12-13`：分支 `exp/applicability-guard`（未合并）：确定性适用性检查 `src/applicability_rules.py`（R1 PEP 家属 / R2 自托管钱包 / R3 转账角色 / R4 币种），接入报告流程（仅提示）；历史报告 4/4 命中、0 误报（样本内）；57 个新测试。见 `MORNING_BRIEF_APPLICABILITY.md`。（Claude Code，Opus 5.5，夜间自主实验）
- `2026-12-12`：收尾：引用核验接入 `analyze_scenario()`（代码从 `multi_agent_experiment.py` 移到 `src/citations.py`）；离线回归测试；case 6 报告样例；README / HANDOFF / requirements / CLI 帮助 / dry-run 文案 / Streamlit case 2 标注修正。（Claude Code，Opus 5.5）
- `2026-12-10`：加入跨模型交接规则（`AGENTS.md` / `CLAUDE.md` / `GEMINI.md`）与第 0 节交接快照。（Claude Code）【12/12 注：这三个文件不在本仓库，也不在上级文件夹 `D:\antigravity-playbook\`，可能建在别处或未保存】
- `2026-12-03`：留出 case 5–6：检索 4/9（调好的 case 为 18/21），报告虚构引用 0；缓存 case 5–6 的 LLM 步骤使评估可离线复现；README 改写为作品集版本；加 LICENSE。（由 git 记录补登）
- `2026-12-02`：默认检索改为 `routed_sections_rerank`（在精排前，LLM 按指引小节标题挑选相关小节并补入候选；每份新报告约 4 次 gateway 调用）。case 3 标准答案 v2：新增反洗钱指引 4.15.1–4.15.2（外包尽调须在机构控制下）为必须项。评估（k=10，三个 case 合计必须项）：原单条 BM25 2/21 → routed 11/21 → rerank 13/21 → 默认 18/21。
- `2026-12-02`：报告流程默认检索改为 `routed_rerank`（粗筛 top-30 后 LLM 精排；`routed` 为不含精排的版本）；此前为 `routed`（规则判定机构监管者并对另一监管者文件降分 ×0.3 → gateway LLM 生成英文检索问题 → RRF 融合），top_k 6→10；gateway 失败自动退回 BM25 并在报告中注明；hkubs_gateway 模式下 prompt 限制在 30,000 字符内（gateway 上限 32,000）。`--retrieval baseline` 可切回旧检索。评估：三个 case 合计 must 命中 2/20（原单条 BM25）→ 11/20（k=10）。
- `2026-12-02`：新增 SFC 反洗钱指引、操守准则、HKMA AML-2、SFC 24EC55；新增 case 4（纯 AML/KYC）；评估脚本 `src/eval_retrieval.py` 与标准答案 `data/eval/gold_answers.json`；设计决策记录见 `LEARNING_LOG.md`。
- `2026-12-01`：换入 SFC/HKMA 官方原文（含 HKMA 2026-10 AI 监管指引）；检索改为按子句保底召回 + 补充 SFC 术语同义词（零售→public）+ 脚注降权；默认 top_k 4→6。
- `2026-12-01`：初始化 `hk-regtech-copilot-v1` 完整可移植骨架，内置 3 份公开要点样本与 3 个测试场景，完成冒烟测试。
