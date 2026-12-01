# Learning Log — design decisions and why

Each entry: what we decided, why, and the tradeoff. Written so every choice can be defended in an interview.

---

## 2026-12-01 · Retrieval basics

**Multi-topic scenarios need clause-level sub-queries.**
Case 1 mixes tokenisation + retail distribution + GenAI. One BM25 query let the tokenisation chunks take every slot; the HKMA GenAI chunk ranked 5th at `top_k=4`, so the report wrongly said "no GenAI guidance".
Fix: split the scenario on punctuation, reserve a slot for each clause's best chunk.
Tradeoff: a slightly longer prompt.

**Bilingual synonym table is a patch, not a solution.**
"大模型" did not match "大语言模型"; "零售" did not match SFC's "offering to the public".
Each fix was a hand-added mapping. Case 3 later showed the limit: "genai" pulled HKMA bank documents while SFC 24EC55 says "AI LMs" (see 2026-12-02).

**Chunk by the regulator's own paragraph numbers.**
SFC circulars are numbered paragraphs, so a chunk is "Para 24-26" and a citation maps to the official text. PDFs are chunked by page.
Footnotes are split into their own chunk and score ×0.5: they are keyword-dense cross-references that outranked operative paragraphs.

## 2026-12-01 · Measuring instead of guessing

**`top_k` 4→6 was a judgment call — and measurement showed it was the wrong lever.**
`top_k` = how many chunks the model may cite. Too few: misses red lines. Too many: cost, latency, and off-target citations.
On case 1, raising k barely helped (2/6 must-items at k=6, 6/6 only at k=30 ≈ 50k chars). The missing paragraphs (prior SFC consultation, technology controls) are things the business never mentioned, so keyword retrieval cannot find them.

**Answer key (`data/eval/gold_answers.json`) labels official paragraphs, not chunk IDs.**
Chunk IDs change whenever chunking changes; paragraph numbers never do.
Labels: `must` (without it the report misses a red line or reaches a wrong conclusion), `nice`, `conditional` (depends on an unstated fact → belongs in Missing Facts), `expected_gaps` (the right answer is "not covered"), `wrong_regulator`.
Test for must vs nice: "if this paragraph were not in the prompt, what would the report get wrong?"

**`src/eval_retrieval.py` reports recall and cost together.**
Item recall (a red line counts as found if any of its paragraphs is retrieved), paragraph recall (stricter), prompt chars (cost), wrong-regulator chunks (noise).

## 2026-12-01 · Three retrieval strategies

1. **Expand to whole document** (`expand_to_documents`): once a short circular is retrieved, send all of it (cap 25k chars, max 2 docs). Mirrors how a compliance officer reads the whole circular.
2. **LLM query rewrite** (`query_rewrite.py`): the gateway LLM rewrites the scenario into English compliance-officer questions covering unmentioned issues; retrieve per question, round-robin merge. Results cached for reproducible evals.
3. **Both.**

| k=6 | Case 1 | Case 3 |
|---|---|---|
| baseline | 2/6 | 0/8 |
| expand | 6/6 | 0/8 (expanded bank-only docs) |
| rewrite | 3/6 | 3/8 |
| rewrite+expand | 5/6 | 8/8 |

Lesson: case 1 alone pointed to "expand"; case 3 reversed it. Never tune on one case.
Caveats: the rewrite prompt's generic checklist overlaps the answer keys (optimistic scores); rewrite output varies between runs; rewrite+expand prompt reached 49k chars on case 3.

## 2026-12-02 · Who regulates whom

**First compliance question is always "which regulator licensed this firm".**
Banks → HKMA; brokers / asset managers / VA platforms → SFC; insurers → IA. PDPO (privacy) and AMLO (AML) apply across sectors.
HKMA AI documents bind banks only; citing them for an SFC-licensed firm is citing the wrong regulator.

**Case 3 retargeted from "持牌机构" to an SFC-licensed broker**, because the target RegTech startups' clients are mostly SFC-licensed. Only the regulator identity changed in the scenario.

**Old vs new rules (lex posterior), within the same regulator and scope:** overlapping → newest; complementary → both are must; conflicting → newest. E.g. HKMA 2024 "human-in-the-loop in early stage" vs HKMA 2026 allowing "human-on-the-loop" → 2026 wins.

**Case 3 judged high-risk** under SFC 24EC55 paras 8-9 (automated KYC conclusions and AI risk warnings to retail can misinform investors). This makes para 18 (human in the loop) and para 30 (notify SFC) must-items. Judgment call, recorded in the answer key's `assumptions`.

**Coverage defines who the tool can serve.** Without SFC 24EC55 in the corpus, no retrieval tuning could score on case 3.
