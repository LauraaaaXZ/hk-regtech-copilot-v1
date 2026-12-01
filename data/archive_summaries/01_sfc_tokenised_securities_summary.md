# [Starter Public Summary] SFC Tokenised Securities & Authorised Investment Products

> 注：本文件为用于 V1 冒烟测试的公开监管要点摘要。正式对外演示前，请将 SFC 官网原版 PDF 放入 `data/raw_docs/` 并更新 `data/manifest.json`。

## Section 1: "See-Through" Principle & Complex Product Assessment
SFC adopts a "see-through" approach to tokenised securities: tokenised securities are fundamentally traditional securities with a tokenisation wrapper. Intermediaries must comply with all existing legal and regulatory requirements governing the underlying traditional securities, plus additional safeguards for technology and ownership risks.
Tokenised securities are no longer automatically classified as "complex products" solely because of tokenisation; however, if the underlying product is complex or the tokenisation introduces novel structural risks, complex-product investor protection measures (including suitability assessment and Professional Investor (PI) restrictions where applicable) still apply.

## Section 2: Retail Offering vs. Professional Investor (PI) Restrictions
For SFC-authorised investment products (such as money market funds or bond funds) seeking primary dealing in tokenised form for retail investors in Hong Kong:
- Product providers must obtain prior SFC consultation/approval and satisfy additional requirements on tokenisation arrangement, record of ownership, smart contract audit, and third-party vendor due diligence.
- Secondary trading of tokenised SFC-authorised investment products on virtual asset trading platforms (VATPs) for retail investors requires further specific regulatory clearance and robust investor protection controls.
- Use of public permissionless blockchains without adequate controls over ownership record finality, forks, or cyber risk is a high-risk red flag for retail offerings; permissioned or well-controlled architectures with clear legal ownership registers are expected.

## Section 3: Due Diligence, Smart Contract Audit & Disclosure
Intermediaries distributing or managing tokenised securities must conduct due diligence on the issuer, the technology provider, smart contract security (independent audit), cybersecurity, business continuity planning (BCP), and custody/private key management arrangements.
Product disclosures must clearly explain in plain language: whether off-chain or on-chain records constitute legal ownership, settlement finality, fork handling, and technology/cyber risks.
