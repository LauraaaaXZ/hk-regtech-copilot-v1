# 官方公开监管原文语料清单（正式演示前放入 `data/raw_docs/`）

> **用法**：从下方官方入口下载 PDF 放进 `data/raw_docs/`，在 `data/manifest.json` 登记 `filename` 与 `source_url`，然后运行 `python src\ingest.py` 即可自动完成按页切块与索引更新。

---

## 1. 香港证监会（SFC）官方通函
入口：[SFC Circulars Portal](https://apps.sfc.hk/edistributionWeb/gateway/EN/circular/)

| 编号 | 文件名（在官网按标题检索 PDF） | 发布/更新节点 | 在 Demo 中的作用 |
| :--- | :--- | :--- | :--- |
| `SFC-01` | *Circular on intermediaries engaging in tokenised securities-related activities* | 2023-11-02（及后续更新） | 覆盖「相同业务、相同风险、相同规则」、穿透原则、私钥托管与复杂产品评估 |
| `SFC-02` | *Circular on tokenisation of SFC-authorised investment products* | 2023-11-02（2026-04 扩展二级市场框架） | 覆盖代币化基金向香港零售投资者发售、一级申赎与持牌 VATP 二级交易红线 |

## 2. 香港金融管理局（HKMA）官方通函与制度文件
入口：[HKMA Circulars & Guidelines](https://www.hkma.gov.hk/eng/regulatory-resources/regulatory-guides/circulars/)

| 编号 | 文件名（在官网按标题检索 PDF） | 发布/更新节点 | 在 Demo 中的作用 |
| :--- | :--- | :--- | :--- |
| `HKMA-01` | *Sale and distribution of tokenised products* | 2024-02-20 | 覆盖认可机构（AI）分销代币化产品时的尽调、披露与风险管理 |
| `HKMA-02` | *Consumer Protection in respect of Use of Generative Artificial Intelligence* | 2024-08-19 | 覆盖银行/持牌机构使用 GenAI 时的四大原则（问责、可解释与人工复核、透明、PDPO 数据隐私） |
| `HKMA-03` | *Stablecoins Ordinance (Cap. 656)* / Stablecoin Issuer Licensing Guidelines | 2025–2026 实施 | 覆盖法币参考稳定币发行人牌照、100% 储备资产支持与 AML/CFT 要求 |

## 3. 跨境投资通道公开规则摘要
* 可保留当前已内置的 `03_cross_border_channels_summary.md`，或补充外管局（SAFE）/ 发改委公开政策原文要点（**严格保持 100% 公开法规，不混入任何非公开项目信息**）。
