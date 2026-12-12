# Morning brief: applicability guard (branch `exp/applicability-guard`, not merged, not pushed)

**Result:** a deterministic post-check (`src/applicability_rules.py`, 4 rules) runs after every generated report. On the 15 real reports in `outputs/` it catches every applicability error I labelled (4/4) with 0 false alarms. **Caveat: in-sample.** I wrote the rules after reading these same reports, so this is the 18/21 kind of number, not the 4/9 kind. Zero LLM calls; `gold_answers.json`, the caches and `chunks.json` are byte-identical (hash-checked).

## Rules and their official paragraphs (all checked in `chunks.json` by tests)
| Rule | Fires when | Basis (paragraph IDs) |
|---|---|---|
| R1 PEP_FAMILY | the scenario's relative is outside the closed family list (brother, in-law, business partner…) and the report applies PEP measures without addressing the definition | SFC-AML-2023 4.11.7(b), 4.11.20(b), 4.11.21(b), 4.11.8; HKMA-AML2-2023 4.9.7(b), 4.9.14, 4.9.15, 4.9.8; measures 4.11.12/4.11.16, HKMA 4.9.10/4.9.11/4.9.18/4.9.23 |
| R2 UNHOSTED | a sentence about a self-custody wallet cites 12.11.5–12.11.24 / 12.12 / 12.13 | SFC-AML-2023 12.11.3 ("…unhosted wallets are set out in paragraphs 12.14") |
| R3 VA_ROLE | an incoming transfer is given an ordering-institution-only paragraph (or the reverse) | role from each paragraph's opening words: 12.11.5/6/9/10/12–17 ordering; 12.11.20–21 beneficiary; 12.11.22–24 instructed |
| R4 CURRENCY | the $8,000 threshold is written as US dollars | 12.11.5, 12.14.2 say "$8,000" (no "US") |

Left out on purpose: the corpus does not define the FATF grey list vs black list, "$ = HKD", or whether a deputy minister counts as senior. Rules there would rest on outside knowledge.

## Before / After on real historical reports (`python src/eval_applicability.py`)
| Report | Before (citation check only) | After: guard fires | My label |
|---|---|---|---|
| case 4, 12-02 20:47 | 0 fabricated, looks clean | 🔴 R1: "明确属于非香港PEP" for a brother; also notes 4.11.7 was not in the evidence | true error |
| case 4 rerun, 12-02 21:33 | 0 fabricated | 🟡 R1: conditional, but on the brother's status, not on sibling ∉ family | true error |
| case 5, 12-02 22:02 | 0 fabricated | 🟡 R3: 12.11.15 (ordering) used for the *incoming* BTC; 🟢 R4 ×2: "8,000 美元" | true errors |
| 12 other reports (cases 1, 3, 6, multi-agent, bake-off) | — | nothing fires | no errors of these kinds |
Rule-level totals: **TP 4, FP 0, FN 0**. Unit-level noise after round 1: case 4 went from 4 warnings to 1 per report.

**Correction to LEARNING_LOG (please check):** it says case 5 "applied the 12.11.15 threshold to the unhosted-wallet withdrawal". The report actually cites **12.14.2** for the wallet, which is the correct paragraph, and the $8,000 there comes from 12.14.2's own footnote 167. The 12.11.15 error is on the *incoming* BTC, where the platform is the beneficiary institution. I did not edit LEARNING_LOG.

## Tests
- `python -m pytest tests -q` → **58 passed**: 57 new (20 check every rule-table quote against the corpus, 37 behaviour tests: true/false positives, mixed Chinese/English, negations, questions) plus `test_eval_regression` (18/21, 4/9) still passing.
- Pipeline (stubbed LLM, cached retrieval): case 4 → R1 shown; case 6 → "未触发"; a forced crash inside the guard → report still returned with a ⚠️ note.

## Self-critique: boundaries found and fixed (each pinned by a test)
1. Missing-fact questions ("以确认是否属于PEP") were flagged → prose lines with ？/是否/whether are skipped; table rows still checked.
2. A generic negation list hid real errors ("冷钱包（不在任何交易所）") → negation must be about the rule itself.
3. "接收机构收到完整信息" read as an incoming transfer → role names stripped; direction needs a transfer word.
4. "business partner" matched the family word "partner" → it routes to the close-associate path. Also fixed: "father-in-law", "president of a private company", the "视为PEP" synonym.
**Still missed (known):** an obligation stated inside a 是否-sentence in prose; a wallet described without keywords ("客户自己保管私钥的地址"); PEP measures implied without any PEP word.

Side finding: ingest merged 12.11.12 into chunk `para12.11.11`, so a correct citation of "12.11.12" would look fabricated to `check_citations`.

## Decisions for you this morning
1. **Merge into main as advisory output?** Gain: the "适用性错误怎么防" interview answer becomes real code with numbers. Risk: the 4/4 is in-sample. Undo: easy (one revert; the guard is isolated in try/except). My recommendation: merge, and say "in-sample" whenever quoting it.
2. **Spend ~6 gateway calls on fresh reports (new case 7 + reruns of cases 4/5) to measure the guard out of sample?** Only that turns 4/4 into a defensible number. It needs your quota, so I did not do it.
3. **How hard should it act?** Today it only warns. Option B: downgrade the 🔴 row to 🟡 automatically when R1 fires. More protective, but it edits model output and can be wrong (keyword rules). Recommendation: stay advisory until decision 2 gives out-of-sample numbers.

Files: `src/applicability_rules.py`, `src/eval_applicability.py`, `tests/test_applicability_rules.py`, `src/analyzer.py` (+15 lines), `HANDOFF.md` (log line), this brief.
