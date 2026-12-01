# [Starter Public Summary] HKMA Tokenised Product Distribution & GenAI Consumer Protection

> 注：本文件为用于 V1 冒烟测试的公开监管要点摘要。正式对外演示前，请将 HKMA 官网原版 PDF 放入 `data/raw_docs/` 并更新 `data/manifest.json`。

## Section 1: HKMA Sale and Distribution of Tokenised Products (AIs)
Authorized Institutions (AIs) in Hong Kong distributing tokenised products (such as tokenised deposits, tokenised structured products, or RWA tokens not solely governed by SFC) must apply the "same risk, same regulation" principle.
Before launching or distributing a tokenised product, an AI must:
- Perform comprehensive due diligence on the product structure, underlying assets, DLT network resilience, smart contract vulnerabilities, and custody arrangements.
- Ensure adequate product disclosure to customers covering technology risks, settlement finality, and redemption/liquidity mechanics.
- Maintain robust risk management, anti-money laundering / counter-financing of terrorism (AML/CFT) controls, and prior notification/discussion with HKMA where novel tokenisation structures are involved.

## Section 2: HKMA Consumer Protection in respect of Use of Generative AI (GenAI)
When financial institutions adopt Generative AI / Large Language Models (LLMs) in customer-facing services, advisory, or internal workflows affecting customers (such as generating product disclosures or client due diligence summaries), HKMA expects adherence to four core principles:
1. **Governance and Accountability**: Senior management remains fully accountable for GenAI outputs; clear policies must govern model selection, third-party vendor oversight, and periodic review.
2. **Fairness and Explainability**: Institutions must mitigate hallucination, bias, and inaccurate financial/risk statements. High-impact outputs (such as risk disclosures or compliance determinations) require human-in-the-loop (HITL) verification and clear audit trails.
3. **Transparency and Disclosure**: Where GenAI materially interacts with customers or generates customer-facing communications, appropriate transparency and human escalation channels should be provided.
4. **Data Privacy and Protection**: Customer personal data (under PDPO) and confidential banking information must not be leaked to unauthorized external LLM endpoints; strict data minimization, masking, and access controls are mandatory.
