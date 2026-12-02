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

## 2026-12-02 · Core compliance corpus (AML/CFT + Code of Conduct)

**Why add non-AI documents:** real RegTech demand (KYC, AML monitoring, regulatory change) centres on core compliance; the corpus was AI-heavy.
Added SFC AML/CFT Guideline (Jun 2023, 211 pp), SFC Code of Conduct (Jan 2026, 278 pp), HKMA AML-2 (May 2023, 91 pp). Corpus: 122 → 839 chunks.

**Whole documents chunked by their own paragraph numbers (option B), not by page (A) or hand-picked chapters (C).**
Page citations weaken "traceable to the clause"; hand-picking chapters pre-filters for the test cases and inflates scores.
Chunker (`chunk_guideline_pdf`, opt-in via `"chunking": "guideline_paras"` in the manifest):
- Table-of-contents pages detected by bare page-number lines (TOC 20-30% of lines, body ~2%); otherwise the TOC's "1.1, 1.2…" hijack the numbering.
- Real paragraph IDs = longest increasing subsequence of line-start marks; greedy "keep if larger" would be derailed by one stray cross-reference.
- Group same-chapter paragraphs up to 1,600 chars; break at sub-section headings (4.10 before 4.10.1); split oversized paragraphs into `_partN` keeping the official ID.
- Schedules/appendices after the numbered body fall back to page chunks.
Known gap: letter-suffixed IDs ("5.1A") are not recognised; their text merges into the previous paragraph.

**Effect of 6x corpus growth (k=6, must-items):**

| strategy | case 1 before→after | case 3 before→after |
|---|---|---|
| baseline | 2→2 | 0→0 |
| expand | 6→6 | 0→0 |
| rewrite | 3→1 | 3→4 |
| rewrite+expand | 5→4 | 8→8 |

Case 1 rewrite dropped because the LLM queries literally say "SFC Code of Conduct" / "professional investors" — a document that now exists and is long, so its chunks win those queries. More coverage = more competition; single-stage top-k is starting to break, which motivates the two-stage (coarse recall → LLM rerank) design planned next.

## 2026-12-02 · Literature check: old road vs current practice

Honest audit: the retrieval fixes so far (sub-queries, hand-written CN→EN synonyms, LLM query rewrite, whole-document expansion) were patches for observed failures, built without first checking how others solve them.

| Current practice (2025-26) | Evidence | Us |
|---|---|---|
| Chunk by document structure | widely recommended | ✅ paragraph-number chunking |
| Paragraph-level answer key + recall@k | RegNLP/ObliQA (ADGM regs, ~28k Qs) does the same | ✅ |
| Multi-query rewrite | common | ✅ |
| Hybrid BM25 + dense embeddings, fused (RRF) | RIRAG-2025 FusionRAG: recall@10 78.2 vs BM25 64.2 vs dense-only 49.1 | ❌ BM25 only; synonym table is a brittle stand-in for multilingual embeddings |
| Contextual chunks (prepend doc/section context before indexing) | Anthropic: top-20 failures −35% (embeddings), −49% (+BM25), −67% (+rerank) | ❌ chunks lack heading context |
| Retrieve ~50 → rerank to a few | standard two-stage | ⏳ planned |
| Metadata filters (regulator, doc type, date) | standard | ❌ (the "routing" idea) |
| LLM extracts facts, deterministic rules decide | research frontier (PolicyGuard, GraphCompliance), not yet consensus | 💡 user's "certain pool" idea; matches this trend |

Caveats: figures are each source's own benchmarks (Anthropic tested code, papers, fiction — not regulations); a 2026 financial benchmark found BM25 beat a dense method, so gains are dataset-specific → always confirm on our own eval. "RAG complexity should be earned": add a component only when the eval shows it helps.

## 2026-12-02 · Side-session experiments (multi-agent, model backends)

**The HKUBS gateway rejects prompts over 32,000 characters** (gateway policy, `RequestTooLargeError`). Whole-document expansion produces 31-44k chars for cases 1/3, so it cannot be sent there; with a 24k evidence budget case 1 fell 6/6 → 3/6. Lesson: retrieval-only evals never send the prompt, so they hid a hard deployment limit. Every strategy needs a size budget per backend.

**Multi-agent at retrieval (5 function perspectives × 3 queries, 5 calls) lost** to a control of 1 call producing 15 queries from the same checklist, and pulled 8 wrong-regulator chunks into case 3. Splitting into perspectives added cost without recall.
**Multi-agent at writing (7 calls) vs single writer (1 call)**, case 3: tie on measurable errors (0 fabricated, 0 wrong-regulator, 7/8 must-items cited); multi described gaps better. n=1, weak evidence.

**Report-writer bake-off via GetRun (OpenAI-compatible reseller)**, same evidence: kimi-k3 6/6 and 8/8 with no hidden reasoning tokens; deepseek-v4-flash 6/6 but 0/8 (spent all tokens thinking, truncated); qwen3.8-flash over-refused (14 "not covered" flags); glm-5.3-flash 0/6 (truncated). All runs: 0 fabricated, 0 wrong-regulator citations. One run per case; prices unconfirmed.
Operational gotchas: stream long responses (proxy kills idle connections), parse SSE as bytes (U+2028 inside JSON), send long requests sequentially, give reasoning models a large `max_tokens`.
Data rule: a reseller's retention terms are unknown, so only public regulatory text and fictional scenarios go through it.

## 2026-12-02 · Step 1 tried: section headings as retrieval context — no gain, reverted

**What:** stored each chunk's section heading (e.g. "4.11 Politically exposed persons (PEPs)") as `context` and indexed it with BM25 (cheap, deterministic version of Anthropic's contextual retrieval).
**Result (k = 6/10/20/50, baseline / rewrite / single15):** cases 1 and 3 identical; case 4 rewrite@20 fell 1/6 → 0/6. Reverted the indexing line; kept the `context` field (unused by retrieval, useful for chapter routing later). Re-run confirmed scores identical to before.
**Why it didn't help:** per-query inspection showed rewritten queries already reach the right *section* (PEP query → 4.11 chunks ranked 1-5; third-party query → 11.x at ranks 3-5). Headings help find sections, which was not the bottleneck. Also SFC and HKMA AML guidelines share the same headings, so the boost went to both.
**Real bottlenecks found for case 4:**
1. The rewrite prompt's "generic" checklist is investment-product oriented (product classification, technology and custody, distribution). On a KYC onboarding case it produced 4 of 8 off-topic queries (client classification, licensing, custody). A checklist that looks neutral can still be biased toward the cases it was written on.
2. Round-robin merge at k=6 gives each query one slot first, so off-topic queries take slots.
3. HKMA AML-2's parallel paragraphs compete (regulator filter needed).
Lesson: a technique with strong published gains can do nothing on our data when it does not target our actual failure. Diagnose per query before adding components.

## 2026-12-02 · Autonomous run: A (query prompt) → B (regulator routing) → C (merge)

Rules agreed with the user: fixed order where steps depend on each other; when two designs diverge strongly, run both; rate every conclusion's confidence. Gateway: 6 calls (2 new prompts × 3 cases), all cached.

**A. Query-generation prompt — v1 (product checklist) vs v2_typed (classify scenario type, then type checklist) vs v2_free (no checklist, control).**
Neither v2 beat v1 overall. v2_typed made case 4 queries on-topic, which exposed the next bottleneck: HKMA AML-2's parallel text took the slots (wrong-regulator chunks 2 → 10 at k=20). v2_typed also ticked all four types on case 1, so the "classification" did not filter. Confidence: **low** — one generation per prompt, and LLM sampling noise can be as large as the differences.
Dependency found: A cannot be judged fairly until B removes the duplicate-regulator competition, so B was run on top of all three prompt versions.

**B. Regulator routing (`routing.py`): deterministic keyword rules decide the firm's regulator (证监会/券商/资管 → SFC); other regulator's documents get weight 0 (hard) or 0.3 (soft).**
Hard and soft gave identical scores on every case and k → choose **soft** (same result, keeps conditional rules such as "if the distributor is a bank" reachable). Wrong-regulator chunks fell to 0 everywhere; v1 case 1 @k=20 3→5/6, case 3 @k=10 6→7/8; nothing got worse. Confidence: **high**.

**C. Merge of per-query rankings — round-robin vs reciprocal rank fusion (RRF, 1/(60+rank) summed over queries).**
Must-items summed over cases 1+3+4 (20 total):

| | k=6 | k=10 | k=20 |
|---|---|---|---|
| v1+soft (round-robin) | 5 | 9 | 13 |
| **v1+soft+rrf** | **8** | **11** | 13 |
| typed+soft+rrf | 6 | 8 | 11 |
| free+soft+rrf | 6 | 6 | 10 |

RRF helps most at small k (case 1 @6: 1→4/6) and cost case 3 @10 one item (7→6/8). Confidence: **medium**. Current best: v1 prompt + soft routing + RRF.

**Budget under the gateway's 32k-character cap:** system prompt 1.1k + template 0.1k; k=10 ≈ 15-17k chars of evidence fits; k=20 (27-35k) does not reliably fit.

**Coarse-pool recall for a future rerank stage (v1+soft+rrf):** k=30 → case 1 6/6, case 3 8/8, case 4 1/6; k=50 → case 4 3/6. Cases 1/3: a reranker choosing ~10 of the top 30 could reach full recall within budget. Case 4: the coarse pool itself misses items.
Why case 4 misses: per-query diagnosis shows most must-paragraphs at ranks 5-15 inside the right section (many similar AML paragraphs), and para 4.17.1 ("unable to complete CDD") never appears within the top 40 for any query: the queries say "refusal to provide share register", which shares no keywords with "failure to complete CDD measures". This is a meaning gap keyword search cannot bridge → needs either dense (semantic) retrieval or an LLM choosing sections from headings (the guideline's heading "4.17 Failure to satisfactorily complete CDD measures" is easy for an LLM to match).

## 2026-12-02 · Best retrieval wired into the report pipeline

`analyzer.analyze_scenario` now defaults to `retrieval="routed"` (= eval strategy `v1+soft+rrf`), `top_k=10`. Verified chunk-for-chunk identical to the eval strategy on cases 1, 3, 4.
Design choices:
- **Graceful fallback**: if the query-rewrite call fails, use single-query BM25 with the same regulator routing and state the reason in the report, rather than crash. Cost: a weaker report when the gateway is down; tested with a simulated outage.
- **Size guard**: for `hkubs_gateway`, drop lowest-ranked chunks until system + user prompt ≤ 30,000 chars (gateway cap 32,000). Tested: 40 chunks → 13 kept, 29,936 chars. Current cases use 18-23k at k=10, so nothing is dropped.
- **Transparency**: the dry-run report and CLI print the strategy, detected regulator, generated queries, prompt size and any chunks dropped, so a reviewer can see why each clause was chosen.
- `--retrieval baseline` keeps the old path available for A/B comparison.
Expected effect (must-items, k=10, cases 1+3+4): previous pipeline (single-query BM25) 2/20 → routed 11/20; case 4 still 1/6 (coarse retrieval misses; see autonomous-run notes).

## 2026-12-02 · First end-to-end report on the routed pipeline (case 3, gateway, 1 call)

Prompt 20.5k chars, 10 chunks, 0 dropped. Citation check: 18 citations, **0 fabricated, 0 wrong-regulator** (no HKMA bank documents cited — routing worked).
Must-items: 5/8 cited (human-in-the-loop 18(b) ranked as the top red line; disclosure 17; personal data 24; third-party 26; validation 14-15), 1/8 retrieved but under-used (para 30: report says SFC "encourages" early discussion but misses the mandatory notification for high-risk use), 2/8 not retrieved (para 6 scope; paras 7-9 high-risk definition).
Failure pattern repeats from case 1 day one: because paras 7-9 were not retrieved, the report states the KB lacks a definition of "high-risk use case" — it is in the KB, just not in the evidence. A retrieval miss surfaces as a confident "not covered". → rerank stage should target this.
Also: the report suggested looking at the tokenised-securities circular for the high-risk definition (irrelevant advice, not a citation, so the citation check can't catch it).
Answer-key maintenance: case 3's expected gap "KYC/CDD rules not in KB" is outdated since the SFC AML Guideline was added; the report did not raise AML/CDD duties at all. Case 3 key needs revisiting.
Checker limitation: `[SFC-24EC55#para26, 30]` is parsed as para26 only, so multi-paragraph citations are under-counted.

## 2026-12-02 · Two-stage retrieval: LLM rerank of the coarse top-30

**Design (`rerank.py`):** coarse = routed (v1 queries + soft regulator routing + RRF) top-30; fine = gateway LLM reads the scenario plus a 700-char excerpt of each candidate and returns up to 15 IDs, best first; keep top_k. Excerpts keep the prompt ~25.6k chars (full text would be 44-51k, over the 32k cap) — cost: sentences late in a chunk are invisible to the reranker. Invented IDs are dropped and counted; short answers are filled from the coarse order. Cached per (scenario, candidate list). 3 gateway calls.

| must-items | k=6 routed → rerank | k=10 routed → rerank |
|---|---|---|
| case 1 | 4 → 4 /6 | 4 → **5** /6 (prior SFC consultation, paras 20-21, now in) |
| case 3 | 3 → **5** /8 | 6 → **7** /8 (high-risk definition 7-9 and SFC notification 30 now in; only scope para 6 missing) |
| case 4 | 1 → 1 /6 | 1 → 1 /6 (coarse top-30 contains only 1 must-item; rerank cannot add what coarse missed) |
| total | 8 → 10 /20 | 11 → **13** /20 |

Prompt size also fell (case 3 k=10: 16.3k → 13.7k chars of evidence); wrong-regulator chunks stay 0. One invented ID in three calls (`SFC-24EC55#para1-2`, a real paragraph but not a candidate) — dropped. Confidence: **medium** (one LLM run per case).
Wired into the pipeline as `--retrieval routed_rerank` (2 gateway calls per report: query rewrite + rerank), with fallback to the coarse order if the rerank call fails. Not yet the default.

**Citation checker fix:** `[SFC-24EC55#para26, 30]` and `para26(c), 27` now expand to every listed paragraph. Re-scoring the earlier case 3 report: 18 → 20 citations, still 0 fabricated. Caveat: "cited" ≠ "cited for the right point" — that report cites para 30 for "SFC encourages early discussion", not the mandatory notification.

## 2026-12-02 · Case 3 real report on the rerank default; section routing from headings

**Case 3 report (routed_rerank, 1 gateway call — rewrite and rerank were cached):** 7/8 must-items cited (was 5/8 + partial), 0 fabricated, 0 wrong-regulator. Fixed vs the previous report: high-risk definition (para 8) cited instead of "not covered"; para 30 now stated as a notification *obligation*; no irrelevant advice; PCPD framework correctly flagged as a real gap; HKMA rules correctly explained as not applicable. Remaining: scope para 6 never retrieved; the report states KYC conclusions "fit the high-risk definition" — para 8 only lists investment advice/research, so this is a judgment and should be worded as one.

**Section routing (`section_route.py`):** the gateway LLM picks ≤6 sections from the firm-regulator's guideline headings (41 headings, mostly SFC AML Guideline); the best chunks of each section (RRF over the rewritten queries) join the rerank pool. Bridges meaning gaps BM25 can't (scenario "refuses share registers" ↔ heading "4.17 Failure to satisfactorily complete CDD measures").
Case 4 picks were 4.3, 4.11, 4.13, 4.9, 4.17, 4.14 — 5 of its 6 must sections (chapter 11, third-party payments, has no headings so can't be picked). Cases 1/3 have no relevant headings (their circulars are flat), so the LLM picked AML sections anyway → noise.
Three designs (must-items, k=10, cases 1+3+4):

| design | case 1 | case 3 | case 4 | total |
|---|---|---|---|---|
| rerank only (current default) | 5 | 7 | 1 | 13/20 |
| H1: section chunks displace coarse candidates (pool 30) | 5 | 4 | 5 | 14/20 |
| H2: guaranteed slot per section, no rerank | 2 | 3 | 4 | 9/20 |
| **H1b: section chunks ADDED to coarse top-24, 600-char excerpts** | **6** | **7** | **5** | **18/20** |

Lessons: (1) an add-on candidate source must not displace the main one — H1's noise pushed case 3's real evidence out of the pool; (2) without the reranker as gatekeeper, noisy sources hurt (H2). Case 1's 5→6 under H1b is NOT a section-routing effect (its added sections are irrelevant) — likely pool/excerpt change or LLM variance. Confidence: **medium** (three LLM steps, one run each). Gateway: 10 calls this round (1 report, 3 section picks, 6 reranks).
Wired as `--retrieval routed_sections_rerank` (4 gateway calls per new report: rewrite, sections, rerank, write). Not default yet.
Bug found and fixed: section-added chunks carry no BM25 `score`; dry-run report, CLI and UI now tolerate that.

## 2026-12-02 · Case 3 answer key v2; section routing becomes the default

**Case 3 key v2 (agreed with user):** the SFC AML Guideline is now in the KB, so "KYC rules not covered" was removed from expected gaps. New must-item: AML Guideline 4.15.1-4.15.2 — CDD can be outsourced only under the firm's own procedures and the firm's control, and the firm keeps ultimate responsibility; fully automated KYC conclusions by an external model with no human review breaks that. New nice-items: 4.2.1 (reliable, independent verification sources), 3.2 (AML systems approved by senior management), 8.3 (CDD record keeping).
Re-scored (must-items, k=10, cases 1+3+4 = 21): baseline 2, routed 11, routed_rerank 13, **routed_sections_rerank 18**. No strategy retrieves 4.15 for case 3 yet (the section router picked 4.1/4.5/4.17 for it, not 4.15).

**Default retrieval is now `routed_sections_rerank`** (user decision): KYC/AML scenarios — the demo's focus — improve most (case 4 1/6 → 5/6) and no case got worse. Cost: up to 4 gateway calls per new report (rewrite, sections, rerank, write); headings-less documents yield noisy section picks that the reranker must filter.

## 2026-12-02 · Case 4: pure AML/KYC

**Scenario:** SFC-licensed broker onboarding a BVI holding company (two offshore layers), beneficial owner in a FATF increased-monitoring jurisdiction whose *brother* is a deputy minister, first HK$20m from a third-party company account, refuses intermediate share registers.

**Two deliberate traps in the answer key:**
- Siblings are not PEP family members (SFC AML Guideline 4.11.7(b): spouse, partner, child, parent, child's spouse/partner). Only the close-associate test (4.11.8) could apply, so PEP measures (4.11.12) are *conditional*, not automatic.
- FATF grey list ("increased monitoring") → 4.13 extra care; 4.14 is for "call for action" (black list).
- HKMA AML-2 has near-identical wording but binds banks → `wrong_regulator`.

**Evaluator change:** dotted paragraph IDs ("4.10.3-4.10.6") cannot be enumerated, so chunks are now *ranges* compared as tuples ((4,10,3) ≤ (4,10,4) ≤ (4,10,6)). Cases 1 and 3 scores unchanged after the change (regression check).

**Result: every strategy scores 0/6 at k=6-10; even at k=50, at most 1/6.**
- Baseline: the Chinese scenario maps to almost no English tokens (synonym table has AI/tokenisation terms, no AML terms) → retrieves junk.
- Rewrite: queries reach the right *section* (e.g. 4.11 PEP heading) but not the decisive *paragraph* (4.11.7 definition), and HKMA AML-2's parallel text takes slots (10 wrong-regulator chunks at k=50).
- Expand: the AML guideline (354k chars) is far over the 25k cap.

**Implication for the two-stage design:** a fine-stage reranker cannot recover what the coarse stage never retrieved. For long guidelines the coarse stage itself needs routing first — by regulator (an SFC-licensed firm → drop HKMA bank documents) and by chapter heading (CDD questions → Chapter 4) — before BM25.

## 2026-12-02 · Case 4 real report on the default (`routed_sections_rerank`)

Output: `outputs/report_case4_hkubs_gateway_20261202_204703.md`. Gateway: 1 call (report write; rewrite, sections and rerank were cached).

**Citation check:** 16 citations, 13 unique, **0 fabricated, 0 wrong-regulator** (HKMA AML-2 never appeared). All 10 evidence chunks are SFC AML Guideline.
**Must-items raised in the report:** 5/6 — beneficial owners (4.3), CDD failure → do not open (4.17.1, incl. "assess an STR", which 4.17.1 does say), grey list → 4.13 (not 4.14: trap passed), high-risk special requirements (4.9), third-party deposits (11.3/11.5). Missing: PEP definition 4.11.7/4.11.8.

**The important finding: a retrieval miss became a reasoning error.** Without 4.11.7 in the evidence, the model declared the owner "明确属于非香港PEP" because the *brother* is a deputy minister, and ranked full PEP EDD (4.11.12-13) as a 🔴 must. Under 4.11.7 siblings are not family members; PEP measures are only *conditional* (close-associate test 4.11.8). Every citation was real — the error is in what the cited text was applied to, which a citation checker cannot catch. It only half-hedged in the missing-facts list ("确认是否属于非香港PEP").

Why it matters: "No Citation, No Claim" stops invented sources, not wrong applicability. Two fixes, not yet done: (1) retrieval — get 4.11.7 into the evidence whenever 4.11.12 is retrieved (definition-before-obligation); (2) answer-level evaluation — check each 🔴 claim's applicability, not just that its ID exists. This is a strong case for the rules ("certain pool") idea: "is this person a PEP family member" is a closed list, a rule can decide it.

Practical outcome for the demo: the bottom line is still right (CDD cannot be completed → do not open the account), but case 4 should not be shown as flawless until the PEP point is fixed.

## 2026-12-02 · Fix A (prompt applicability rule) — partial

Added hard rule 5 to `prompts/compliance_system.md`: an obligation tied to a status (PEP, high-risk jurisdiction, PI, retail) may be stated as certain only if the evidence contains that status's *definition* and it matches; otherwise write "待确认适用：若 X 属实，则须……", never 🔴, and move the deciding fact to Missing Facts.
Case 4 re-run (`outputs/report_case4_hkubs_gateway_20261202_213309.md`, 1 gateway call): 7 citations, 0 fabricated, 0 wrong-regulator.
- Better: the PEP row now reads conditionally ("若是…则须…") and PEP status became Missing Fact #1.
- Not fixed: the row is still 🔴 (the rule said it must not be), and the reasoning is still off — it asks whether the *brother* is a PEP (he obviously is) instead of whether the *owner* is his family member/close associate. Without 4.11.7 in the evidence, the model can hedge but cannot reason correctly.
- Side effect: fewer citations (16 → 7), each red line still cited. One run only; LLM variance not measured.
Conclusion: a prompt rule makes the model more cautious, not more correct. The real fix needs the definition in the evidence (retrieval fix B) or a rule that decides it (certain pool). Decision deferred until the holdout cases show whether this is a pattern.

## 2026-12-02 · Holdout cases 5 and 6 (drafted, not yet run)

Purpose: check whether the 18/21 is overfitted to cases 1, 3 and 4. Answer keys were written from the guideline text and committed *before* any retrieval or report run on these cases; no tuning on them afterwards.
- Case 5: SFC-licensed VA platform — USDT to an unhosted wallet, BTC from an unlicensed overseas exchange sent by a friend without originator info. Tests AML chapter 12 (never touched in tuning). Traps: HKMA stablecoin guideline (issuer rules) is the wrong regulator; 12.11.5 is the wrong travel-rule paragraph for unhosted wallets.
- Case 6: SFC-licensed asset manager — structured redemptions to three third parties; RM wants to warn the client and wait until month-end. Tests chapters 5/7/11, which have no headings (section routing can't help). Trap: good-faith enquiries are not tipping-off (5.16), warning about a police report is (7.6).

## 2026-12-02 · Holdout results (cases 5 and 6) — the honest number

Keys reviewed by user before the run ("Keys OK"); nothing tuned afterwards. Gateway: ~10 calls (eval: 2 rewrites, 2 section picks, 4 reranks; 2 reports).

**Retrieval, must-items at k=10 (default = hroute_add+rerank):**
| | baseline | routed | rerank | default |
|---|---|---|---|---|
| Case 5 (VA, 4) | 0 | 1 | 1 | 1 |
| Case 6 (STR, 5) | 0 | 3 | 3 | 3 |
| **Holdout 9** | 0 | 4 | 4 | **4/9 (44%)** |
| Tuned cases 1+3+4 (21) | 2 | 11 | 13 | **18/21 (86%)** |

The gap 86% → 44% is the overfitting signal the holdout was meant to catch. The pipeline beats baseline everywhere (0 → 4), but rerank and section routing added nothing on new cases.

**Why (diagnosed from caches, no extra calls):**
- Near misses: case 5 got 12.11.24 (key wants 12.11.22-23) and 12.13.10 (key wants 12.13.3/6/11) — right section, neighbouring paragraph. Strict scoring counts these as misses; I did not relax the frozen key.
- Query rewrite drifts to a fixed checklist: 2 of 8 queries per case were about "professional investor classification" and licensing, irrelevant here.
- Case 5's third-party angle (a friend sends the BTC) never became a query, so 12.10 was never searched.
- Case 6: chapters 5/7 have no headings, so section routing picked VA sections (12.16, 12.10) for a fund manager that does no VA business — noise the reranker had to filter.

**Reports (answer-level, read by hand):** both 0 fabricated, 0 wrong-regulator (HKMA stablecoin bait passed in case 5).
- Case 6 is strong: tipping-off 🔴, STR not at month-end 🔴, third-party payments 🔴, MLRO internal report, red-flag investigation — all 5 issues raised in substance (two via neighbouring paragraphs). The 5.16 trap was handled honestly: without 5.16 in evidence it marked "can the RM ask questions without tipping off" as not covered instead of guessing.
- Case 5 is weaker: unhosted-wallet duties correct (12.14.2/12.14.3), missing originator info handled via 12.11.24. But it applied the ordering-institution HK$8,000 threshold (12.11.15) to the unhosted-wallet withdrawal — the trap in the key — and called it "8,000 美元" (the guideline's $ is HKD). It did not flag the friend's BTC as a third-party deposit.
- Lesson: strict paragraph recall understates report quality (the model reasons well from neighbouring paragraphs), but the failures that remain are applicability errors again — same pattern as case 4's PEP point.
