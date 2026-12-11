# PROJECT AUDIT & PORTFOLIO — hk-regtech-copilot-v1

- 体检日期：2026-12-12（Claude Code，Opus 5.5，只读体检；除本文件外未改动仓库任何文件）
- 体检范围：`git ls-files` 全部 43 个跟踪文件 + 本地未跟踪的 `outputs/`、`data/processed/`
- 体检方式：读代码与文档；在**临时副本**中离线重跑评估、索引与 dry-run（故意填入无效密钥，确保 0 次 LLM 调用、0 次额度消耗、不改动仓库里的缓存）

> **2026-12-12 更新**：第 2 节收尾清单第 1–7 项已完成（本地，未提交）。下文第 1 节保留体检当时的原貌；第 3 节已按完成后的状态更新。

---

## 0. 一句话结论

**核心功能已完工且可复现**：官方条文入库 → 双语 BM25 → 监管者路由 → LLM 改写/选节/精排 → 带强制引用的报告，评估数字（调参集 18/21、留出集 4/9）我已离线复现、完全一致。剩下的是**收尾和措辞问题**，不是功能缺口：README 有两处说得比代码多，HANDOFF 过时且有一处未提交改动，作品集访客看不到任何报告样例。

---

## 1. 真实完成度盘点

### 1.1 已完工（经我亲自运行或读代码确认）

| 模块 | 文件 | 证据 |
|---|---|---|
| 按官方段落号切块入库 | `src/ingest.py`（440 行） | 临时副本重建索引：839 chunks，与仓库现有 `chunks.json` **逐字节相同**（确定性可复现） |
| 中英双语 BM25（纯 Python） | `src/retriever.py` | CJK 单字+二字切分、中→英同义词表、脚注降权 ×0.5 |
| 监管者路由（确定性规则） | `src/routing.py`（38 行） | case 6 dry-run 判定 `SFC`；自定义银行场景判定 `HKMA` |
| LLM 检索问题改写 + RRF 融合 | `src/query_rewrite.py` | 3 个 prompt 版本（v1 / typed / free）都在评估里比较过 |
| 按指引标题选节 | `src/section_route.py` | 264/839 个 chunk 带小节标题（仅 SFC-AML、SFC-COC、HKMA-AML2） |
| LLM 精排 + 丢弃编造 ID | `src/rerank.py` | 模型返回的 ID 不在候选里就丢弃并计数 |
| 全链路降级 | `src/analyzer.py` `retrieve()` | 无密钥时实测：自动退回单条 BM25，并在输出中写明原因 |
| Prompt 字数预算 | `analyzer.fit_to_budget` | 超 30k 字符从排名最低处删条款并报告删了几条 |
| 4 种后端 | `analyzer.py` | dry_run / hkubs_gateway / ollama / openai_compat |
| CLI | `src/cli_demo.py` | case 6 dry-run 实测通过 |
| Streamlit 页面 | `app.py` | `py_compile` 通过；**未实际启动浏览器验证**（未验证） |
| 段落级标准答案 + 召回评估 | `data/eval/gold_answers.json`、`src/eval_retrieval.py` | 5 个 case（1,3,4,5,6），共 30 个必须项 |
| LLM 缓存使评估离线可复现 | `data/eval/*_cache.json` | 离线重跑结果见下表，**与 README 完全一致** |
| 留出集纪律 | git 历史 | 提交 `a4f973e`（冻结 case 5–6 答案）早于 `d04c06d`（首次跑分），可从 git 时间线验证 |
| 文档 | `README.md`、`LEARNING_LOG.md`（31 KB 决策记录）、`docs/OFFICIAL_SOURCES.md`、`LICENSE`（MIT） | — |

**离线复现的评估结果（k=10，必须项命中数）**

| Case | 基线 BM25 | 默认管线 | 用途 |
|---|---|---|---|
| 1 | 2/6 | 6/6 | 调参 |
| 3 | 0/9 | 7/9 | 调参 |
| 4 | 0/6 | 5/6 | 调参 |
| **调参合计** | **2/21** | **18/21（86%）** | |
| 5 | 0/4 | 1/4 | 留出 |
| 6 | 0/5 | 3/5 | 留出 |
| **留出合计** | **0/9** | **4/9（44%）** | |

另：基线在 case 3、5 各混入 4 条错误监管者文件，默认管线全部为 0。

README 中的语料数字也已核对：839 chunks ✓，SFC AML 指引 211 页 ✓、353,962 字符（README 写 354k）✓，操守准则 278 页 ✓。

### 1.2 实验性代码（存在且跑过，但不在主流程里）

| 文件 | 内容 | 注意 |
|---|---|---|
| `src/multi_agent_experiment.py` | 单写手 vs 7 调用多智能体写报告；含引用检查器 `check_citations` | 只跑过 case 3，n=1 |
| `src/model_bakeoff.py` | 4 个模型写报告对比（经 OpenAI 兼容转售商） | 每 case 1 次，价格未确认（LEARNING_LOG 自述） |
| `src/perspectives.py` | 多视角生成检索问题 | 被评估脚本引用，未进默认管线 |

这些可以在作品集里作为"做过的对照实验"，但**不能说成产品功能**。

### 1.3 未完工

| 项 | 现状 |
|---|---|
| Case 2（跨境通道） | 仍依赖 AI 写的摘要（`03_cross_border_channels_summary.md`，manifest 标 `starter_summary`），已排除在评估外，但**仍出现在 Streamlit 下拉菜单里** |
| Case 7 | HANDOFF 说 12/4 有对话在做，仓库里没有（`test_cases.json` 只有 1–6） |
| README「Next steps」5 项 | 规则表判定定义、定义优先检索、改写漂移修复、稠密+BM25 混合、答案级评估——**全部未实现** |
| 报告运行间方差 | README 已自承每份报告只跑 1 次 |
| 自动化测试 / CI | 体检时没有；12/12 已加离线回归测试，仍无 CI |

### 1.4 明显问题（按影响排序）

1. **README 说"citations checked"，但主流程不检查引用。** 架构图最后一步写 `report writer, prompt ≤30k chars, citations checked`。实际上 `analyze_scenario()` 生成报告后直接返回；引用检查器只在 `src/multi_agent_experiment.py:168` 的实验脚本里，留出集报告是"read by hand"（LEARNING_LOG 第 285 行）。面试被追问会露馅。
2. **README 说 dry_run "no LLM"，对新场景不成立。** 默认检索策略下，dry_run 仍会调用 gateway 做改写/选节/精排；只有 6 个测试场景因为有缓存才不调用。我在临时副本里用新场景跑 dry_run，确实走到了 gateway 调用（因无效密钥而降级）。代码里的 dry-run 报告文案其实已写明这点，是 README 漏了。
3. **作品集访客看不到任何报告样例。** `outputs/` 在 `.gitignore` 里，README 引用的 case 6 报告只在本地。别人 clone 后没有 gateway 密钥，只能看到 dry-run 检索列表。
4. **HANDOFF.md 过时且有未提交改动。**
   - 未提交的第 0 节写着「git 工作区干净」，但它本身就是唯一未提交的改动；
   - 变更日志说 12/10 加入了 `AGENTS.md` / `CLAUDE.md` / `GEMINI.md`，这三个文件**在仓库里不存在**；
   - 第 1 节仍写「共 103 chunks」「HKMA 按页切块」，实际是 839 chunks、主要按段落号切块。
5. **`requirements.txt` 把课程 SDK `hkubs-genai` 列为必装。** 它只在调用 gateway 时才延迟导入。外部访客如果装不上它（是否在公开 PyPI 我**未验证**；本机已装 0.3.0），`pip install -r requirements.txt` 会整体失败，连 dry_run 都跑不了。
6. **小的过时文案**（不影响运行）：
   - `src/cli_demo.py:29` `--case` 帮助写「1, 2, or 3」，实际有 1–6；
   - `analyzer.build_dry_run_report` 写「LLM 从 30 条候选中挑选」，默认策略的候选池其实是 ≤36 条；
   - `app.py` 的后端下拉默认 `hkubs_gateway`，模型列表写死为课程模型名；没有密钥的访客第一次点按钮会直接报错；
   - `app.py` 的监管者过滤在精排**之后**才执行，勾选后条款数会少于 Top-K 滑块。
7. **无自动化回归。** 现在 18/21 和 4/9 靠手动跑脚本确认，改一行检索代码没有东西拦着。

安全检查：`.env` 从未进入 git 历史；跟踪文件中未发现形如真实密钥的字符串；个人求职笔记 `docs/TARGET_STARTUPS_HK.md` 已被 `.gitignore` 排除。本地分支与 `origin/main` 同步（仅 HANDOFF.md 未提交）。

---

## 2. 最省力的收尾清单

按「对作品集的价值 ÷ 工作量」排序。前 4 项合计约 1 小时，做完就可以对外展示。

| # | 做什么 | 工作量 | 为什么值得 |
|---|---|---|---|
| 1 | **改 README 两句话**：`citations checked` → `citation IDs checked offline in experiments`（或做第 7 项后保留原话）；dry_run 说明补一句「新场景仍会调用 LLM 做检索，测试场景已缓存」 | 5 分钟 | 消除面试中最容易被戳穿的两处 |
| 2 | **处理 HANDOFF.md**：删掉不存在的 AGENTS/CLAUDE/GEMINI 那行，把第 1 节的「103 chunks / 按页切块」改成现状，然后提交 | 10 分钟 | 仓库里不再有自相矛盾的文档 |
| 3 | **放 1–2 份真实报告样例进仓库**：如把 `outputs/report_case6_hkubs_gateway_20261202_220302.md` 复制到 `docs/examples/`，README 链接过去 | 10 分钟 | 访客无需密钥就能看到成品；先自己读一遍确认无敏感内容 |
| 4 | **`requirements.txt` 把 `hkubs-genai` 改为注释掉的可选依赖** | 2 分钟 | 外部访客 `pip install` 不再因课程 SDK 失败 |
| 5 | 修 3 处过时文案（cli 帮助、「30 条候选」、Streamlit 下拉中给 case 2 加「⚠️ 摘要语料」标注） | 10 分钟 | 细节一致性 |
| 6 | 加一个 30 行的回归测试：离线跑评估，断言调参集 = 18、留出集 = 4 | 30 分钟 | 面试可以说"有回归测试锁住评估数字"——**做了才能说** |
| 7 | （可选）把已有的 `check_citations` 接进 `analyze_scenario`，在报告末尾输出"引用 N 条，不在证据中的 0 条" | 1 小时 | 让「No Citation, No Claim」从 prompt 约束变成运行时检查；这是代码复用，不是新研究 |
| 8 | （可选）Streamlit 截图或录屏 GIF 放进 README | 15 分钟 | 作品集视觉素材 |
| 9 | 决定 case 7 继续还是放弃，在 HANDOFF 里写一句 | 1 分钟 | 关闭悬而未决的事项 |

**建议不在收尾阶段做**：README「Next steps」里的 5 项（每项都是新一轮研究+评估，至少半天起步）。保持它们在「Next steps」里，就是诚实的路线图。

---

## 3. 作品集素材（只基于现有代码）

### 3.1 一句话定位

> 面向香港持牌机构合规官的初筛助手：输入中文业务场景，从 SFC / HKMA 官方原文中检索段落，生成每条红线都带段落级引用的报告；配有段落级标准答案和冻结的留出集，诚实报告了泛化差距。

### 3.2 3D 场景用的架构（节点 + 连线）

可以直接映射成 3D 场景里的分层平台：每层一个平面，节点是方块，连线是数据流。括号里是对应文件，全部真实存在。

**第 1 层 · 数据层**
- `N1` 官方原文 12 份（`data/raw_docs/`，11 份官方 + 1 份摘要）
- `N2` 文件登记表（`data/manifest.json`：监管者、文号、日期、官方 URL）
- `N3` 段落号切块器（`src/ingest.py`：目录页识别、最长递增序列校验段落号）
- `N4` 索引 839 chunks（`data/processed/chunks.json`，ID 形如 `SFC-AML-2023#para4.11.7`）

**第 2 层 · 检索层**
- `N5` 监管者路由（`src/routing.py`，确定性关键词规则，非持牌监管者文件 ×0.3）
- `N6` LLM 检索问题改写，8 条（`src/query_rewrite.py`）
- `N7` 双语 BM25（`src/retriever.py`）
- `N8` RRF 融合 → top-24（`query_rewrite.multi_query_search`）
- `N9` LLM 按标题选节，每节补 2 条（`src/section_route.py`）
- `N10` LLM 精排 ≤36 → top-10，丢弃编造 ID（`src/rerank.py`）

**第 3 层 · 生成层**
- `N11` Prompt 预算器 ≤30k 字符（`analyzer.fit_to_budget`）
- `N12` 合规报告写手，4 段式 + 6 条硬规则（`prompts/compliance_system.md`）
- `N12b` 引用核验：引用 ID 必须落在证据里，报告末尾输出统计（`src/citations.py`）
- `N13` 后端切换：dry_run / gateway / Ollama / OpenAI 兼容（`src/analyzer.py`）
- `N14` 界面：CLI（`src/cli_demo.py`）+ Streamlit（`app.py`）

**第 4 层 · 评估层（悬浮在旁边的"质检塔"）**
- `N15` 段落级标准答案：必须项 + 陷阱项（`data/eval/gold_answers.json`）
- `N16` 召回评估器：chunk ID ↔ 段落区间映射（`src/eval_retrieval.py`）+ 离线回归测试（`tests/test_eval_regression.py`）
- `N17` LLM 步骤缓存，离线可复现（`data/eval/*_cache.json`）
- `N18` 实验台：多智能体、模型对比、多视角（3 个实验脚本）

**连线**：N1→N3，N2→N3，N3→N4，N4→N7，场景→N5→N7，场景→N6→N7→N8→N10，N4 标题→N9→N10，N10→N11→N12→N13→N12b→N14；N16 读 N15 并给 N8/N9/N10 打分；N6/N9/N10 ↔ N17。
**降级虚线**（真实存在的 fallback）：N6 失败 → 直接单条 BM25；N9 失败 → 跳过；N10 失败 → 保留粗排顺序。

**场景里的数字面板**（全部可复现）：

| 指标 | 数值 |
|---|---|
| 语料 | 839 段落块；SFC 592 / HKMA 244 / 跨境摘要 3 |
| 检索必须项·调参集 | 2/21 → **18/21** |
| 检索必须项·留出集 | 0/9 → **4/9** |
| 错误监管者混入（case 3、5，基线） | 各 4 条 → 0 |
| 真实报告中虚构引用（4 份，每份 1 次运行） | 0（LEARNING_LOG 记录，部分为人工核对；本次体检**未复核**） |
| 代码规模 | Python 约 2,480 行，32 次提交（2026-12-01 至 12-03） |

### 3.3 面试亮点（每条都能指到代码或数字）

1. **评估先于优化，并主动设了留出集。** 先写段落级标准答案再调检索；调到 18/21 后，在跑之前冻结 case 5–6 的答案（git 提交顺序可证），得到 4/9，并在 README 首屏报告这个差距。
   *可讲的点*：为什么 86% → 44% 说明后两个阶段过拟合；为什么不放宽冻结的答案（相邻段落算 miss）。
2. **引用可以被机器核对。** chunk ID 直接编码官方段落号，评估器把 `para4.10.3-4.10.6` 这类区间映射回段落，所以重新切块不会让标准答案失效（`eval_retrieval.span_of_chunk`）。
3. **规则和 LLM 的分工有理由。** "谁发牌"用可审计的关键词规则（`routing.py`），因为券商与银行的条文措辞几乎相同；语义鸿沟（"拒绝提供股东名册" ↔ "未能完成 CDD"）交给 LLM 读标题。
4. **每个 LLM 步骤都能失败而不中断。** 改写/选节/精排各自有降级路径，原因写进输出——我在无密钥环境实测过。
5. **在真实约束下做工程取舍。** gateway 有 32k 字符上限 → 精排只看 600 字摘录（代价：段落后半的关键句看不到，已在 `rerank.py` 文档注明）；prompt 按排名从低到高裁剪。
6. **能诊断失败类型，而不只报分数。** 剩下的错误不是"编造"，而是"适用性"：把兄弟当成 PEP 家属（case 4）、把机构间转账门槛套到自托管钱包（case 5）。引用检查器抓不到这种错——这直接导出下一步"规则表判定封闭定义"。
7. **做过对照实验，且说明了样本量。** 多智能体 vs 单写手、4 个模型对比、多视角 vs 单次 15 条（带"问题数量相同"的对照组）——都写明 n=1。

### 3.4 面试时不要说的话（代码不支持）

- ✅ 现在可以说"报告生成后自动核对每个引用 ID 是否在证据中"；❌ 但不能说"自动校验引用是否用对"——它抓不到适用性错误
- ❌ "用了向量检索 / 混合检索 / embedding" → 只有 BM25
- ❌ "多智能体架构" → 只是一次对照实验，默认流程是单写手
- ❌ "覆盖跨境资金通道" → 那部分是 AI 摘要，已排除在评估外
- ❌ "准确率 86%" → 那是调参集的**检索召回**，不是报告正确率；留出集是 44%
- ✅ 可以说"有离线回归测试锁住评估数字"；❌ 不能说有 CI 或单元测试覆盖
- ❌ "生产可用" → README 自己定位为原型

---

## 4. 本次体检可查的其他细节

需要时可以要：
- 临时副本里离线重跑评估的完整命令和输出
- 每个 case 未命中的具体段落清单（上面复现时已打印）
- `outputs/` 下 9 份 gateway 真实报告的逐份对照
- 收尾第 6、7 项的具体实现方案（改哪个函数、加几行）
