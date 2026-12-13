# HK RegTech Copilot — citation-grounded compliance pre-screening for Hong Kong

A compliance officer's first-pass screening assistant for Hong Kong financial services. Describe a business scenario (in Chinese or English); it retrieves the relevant paragraphs from official HKMA / SFC documents and writes a screening report in which **every red line carries an inline citation to the official paragraph** — or says plainly that the knowledge base does not cover it.

Design principle: **No Citation, No Claim.**

> Prototype for demonstration and learning. Not legal or compliance advice.

## Interactive Demo & 45s Walkthrough

- **Interactive showcase:** [Live Demo (GitHub Pages)](https://lauraaaaxz.github.io/hk-regtech-copilot-v1/) · [Local HTML](docs/index.html) · [45s Voiced Video (`demo.mp4`)](docs/demo.mp4)

![HK RegTech Copilot Demo](docs/demo.gif)

---

## What a report looks like

For each scenario the report has four parts, modelled on a compliance officer's workflow:

1. **Classification & regulatory triggers** — which regulator, which topics.
2. **Red lines, ranked** — each row: risk level, requirement, impact on this scenario, citation `[Chunk ID | regulator | document – para]` plus a quoted line.
3. **Missing facts** — the 3–5 questions the business side must answer before a conclusion is possible.
4. **Coverage gaps & human review** — what the knowledge base cannot answer, and the next manual step.

Full sample report: [`docs/examples/report_case6_holdout.md`](docs/examples/report_case6_holdout.md) (one run, copied unedited).

Example (case 6, an SFC-licensed asset manager whose relationship manager wants to warn a client about a possible police report and wait until month-end to decide): the report flags tipping-off as a criminal offence (AML Guideline 7.6), STR "as soon as reasonably practical" rather than at month-end (7.5, 7.20), and third-party payments (11.3) — and, lacking the paragraph on good-faith enquiries, marks "can the RM still ask questions?" as *not covered, needs human review* instead of guessing.

---

## Knowledge base (official text only)

| Regulator | Documents |
|---|---|
| SFC | AML/CFT Guideline for LCs and SFC-licensed VASPs (2023, 211 pp); Code of Conduct (2026, 278 pp); circulars on tokenised products (23EC52, 26EC22) and GenAI for licensed corporations (24EC55 + appendix) |
| HKMA | Guideline on AML/CFT for authorized institutions (2023); tokenised product distribution (2024); GenAI (2024); responsible AI (2026); stablecoin issuer guideline (2025) |

839 chunks, cut at official paragraph numbers (e.g. `SFC-AML-2023#para4.11.7`) so a citation points at a paragraph a reviewer can open. Sources and dates are in `data/manifest.json`.

⚠️ Case 2 (cross-border channels) still runs on an AI-written summary, not official text. It is excluded from evaluation and should not be used in a demo.

---

## How retrieval works

```
scenario ─► regulator routing ─► LLM query rewrite (8 queries) ─► bilingual BM25, RRF merge ─► top-24
            (SFC firm → down-weight                                                                │
             HKMA bank rules ×0.3)        LLM picks guideline sections from headings ─► +2 each ───┤
                                                                                                    ▼
                                                     LLM rerank (≤36 candidates, 600-char excerpts) ─► top-10
                                                                                                    ▼
                                                     report writer, prompt ≤30k chars ─► citation IDs checked against evidence
```

- **Bilingual BM25** in pure Python: Chinese scenarios, English regulations; CJK bigrams plus a small CN→EN synonym table.
- **Regulator routing** is deterministic keyword rules: who supervises the firm decides which rulebook applies (a broker is SFC, a bank is HKMA, even when the wording is near-identical).
- **Section routing** uses the guideline's own headings, so long documents (the AML guideline is 354k characters) are searched by chapter, not as one bag of words.
- Every LLM step falls back gracefully (rewrite fails → plain BM25; rerank fails → coarse order) and is cached.
- **Citation check after generation** (`src/citations.py`): every chunk ID the report cites must lie inside the evidence it was given; the report ends with a machine-generated count of citations, IDs outside the evidence, and citations of the other regulator's documents. It cannot tell whether a real paragraph was applied to the right situation.

---

## Evaluation — including where it fails

Paragraph-level answer keys (`data/eval/gold_answers.json`) list, per case, the paragraphs a correct report **must** use, plus traps (wrong-regulator documents, look-alike paragraphs). Score = must-items with at least one paragraph retrieved in the top 10.

| | Baseline BM25 | + rewrite & routing | + rerank | + section routing (default) |
|---|---|---|---|---|
| Cases 1, 3, 4 (used while tuning) | 2/21 | 11/21 | 13/21 | **18/21 (86%)** |
| Cases 5, 6 (holdout, key frozen before first run) | 0/9 | 4/9 | 4/9 | **4/9 (44%)** |

**The holdout gap is the honest number.** The later stages were tuned on cases 1, 3, 4 and did not transfer. Diagnosed causes: query rewriting drifts toward a fixed checklist (2 of 8 queries off-topic), some scenario facts never become queries, and chapters without headings defeat section routing. Several misses are *neighbouring paragraphs* in the right section, which strict scoring counts as misses.

**Report-level checks (4 real reports, cases 3, 4, 5, 6; one run each, so run-to-run variance is not measured; checked by script and by hand before the check was built into the pipeline):**
- **0 fabricated citations, 0 wrong-regulator citations.** Every cited ID was in the evidence passed to the model.
- **The failure that remains is applicability, not invention.** Case 4: the beneficial owner's *brother* is a deputy minister; under AML Guideline 4.11.7 siblings are not PEP family members, but the definition paragraph was not retrieved and the model applied full PEP measures. Case 5: it applied the HK$8,000 travel-rule threshold meant for transfers between institutions to a self-custody-wallet withdrawal. A citation checker cannot catch this — the cited text is real, it is just applied to the wrong situation.
- A prompt rule ("state a status-dependent obligation as certain only if the definition is in evidence") made the model more cautious but not more correct.

Full decision log with numbers and tradeoffs: [`LEARNING_LOG.md`](LEARNING_LOG.md).

---

## Next steps

1. **Rules for closed definitions (neuro-symbolic):** let the LLM extract facts (relationship = sibling), let a small rule table decide (sibling ∉ PEP family list). Targets exactly the applicability failures above.
2. **Definition-before-obligation retrieval:** when an obligation paragraph is retrieved, pull in the paragraph that defines who it applies to.
3. **Fix query-rewrite drift**, then re-test on *new* holdout cases (5 and 6 are no longer unseen once used for fixing).
4. **Hybrid dense + BM25 retrieval** (RegNLP / ObliQA results suggest +10–15 points recall).
5. **Answer-level evaluation:** score whether each red line is applied correctly, not only whether its paragraph was retrieved.

---

## Run it

Python 3.13.

```powershell
pip install -r requirements.txt
# for --mode hkubs_gateway only: pip install hkubs-genai
python src/ingest.py                                   # rebuild data/processed/chunks.json
python src/cli_demo.py --case 6 --mode dry_run         # retrieval + prompt, no report; LLM retrieval steps cached for cases 1-6
python src/eval_retrieval.py --k 10 --strategy baseline hroute_add+rerank   # recall table (LLM steps cached)
python -m pytest tests -q                              # offline: asserts 18/21 tuned, 4/9 holdout (no pytest? python tests/test_eval_regression.py)
```

LLM backends (`--mode`): `hkubs_gateway` (the author's HKU Business School course gateway, needs its credentials), `ollama` (local, e.g. `qwen3:4b`), `openai_compat` (any OpenAI-compatible endpoint via `OPENAI_BASE_URL` / `OPENAI_API_KEY` in `.env`). `dry_run` writes no report, but for a **new** scenario the default retrieval still calls the gateway (query rewrite, section pick, rerank); with no key it falls back to plain BM25 and says so. For zero LLM calls on any scenario, add `--retrieval baseline`.

Web UI:

```powershell
pip install streamlit
streamlit run app.py
```

---

## Project layout

```text
app.py                      Streamlit single-page demo
prompts/                    system prompt (citation + applicability rules) and user template
data/manifest.json          document register: regulator, ref no., date, official URL
data/raw_docs/              official PDFs / circular texts
data/test_cases.json        6 scenarios (5 and 6 are holdout)
data/eval/gold_answers.json paragraph-level answer keys; LLM-step caches
src/ingest.py               paragraph-number chunking (TOC detection, hierarchical IDs)
src/retriever.py            bilingual BM25
src/routing.py              regulator routing rules
src/query_rewrite.py        LLM query rewrite + RRF merge
src/section_route.py        section routing from guideline headings
src/rerank.py               LLM rerank
src/analyzer.py             pipeline, prompt budget, backends
src/citations.py            post-generation citation check
src/cli_demo.py             CLI, saves reports to outputs/
src/eval_retrieval.py       recall@k against the answer keys
tests/                      offline regression test for the README numbers
docs/examples/              sample report (case 6)
```

---

## Authorship, Data Sources & Disclaimer
- **Original Prototype**: Built as an independent, original Proof-of-Concept prototype (developed with AI-assisted coding); problem framing, regulatory mapping, bilingual retrieval design, citation verification rules, and evaluation cases were designed and tested by the author.
- **Data Sources**: Built strictly on publicly available regulatory circulars and guidelines issued by the Hong Kong Monetary Authority (HKMA) and the Securities and Futures Commission (SFC), with inline citations to official source documents.
- **Disclaimer**: For technical demonstration and educational purposes only. Outputs do not constitute legal, regulatory, or compliance advice.
