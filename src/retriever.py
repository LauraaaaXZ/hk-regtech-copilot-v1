"""Pure-Python bilingual (English + Chinese) BM25 retriever with HK RegTech synonym expansion."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
CHUNKS_PATH = BASE_DIR / "data" / "processed" / "chunks.json"

# Lightweight cross-lingual expansion so Chinese queries reliably hit English HKMA/SFC clauses.
BILINGUAL_SYNONYMS: dict[str, list[str]] = {
    "代币化": ["tokenised", "tokenisation", "tokenized", "rwa", "securities"],
    "美债": ["bond", "money", "market", "fund", "underlying", "securities"],
    # SFC calls retail offerings "offering to the public"; the word "retail" rarely appears.
    "零售": ["retail", "public", "investor", "protection", "complex"],
    "基金": ["fund", "authorised", "investment", "product", "unit", "share", "class"],
    "认购": ["subscription", "dealing", "offering", "primary"],
    "持牌": ["licensed", "intermediaries", "corporations"],
    "专业投资者": ["professional", "investor", "pi"],
    "大模型": ["genai", "generative", "llm", "hallucination", "explainability"],
    "语言模型": ["genai", "generative", "llm", "hallucination", "explainability"],
    "生成式": ["genai", "generative", "llm"],
    "人工智能": ["genai", "generative", "llm", "ai", "governance"],
    "尽调": ["due", "diligence", "kyc", "aml", "customer"],
    "托管": ["custody", "private", "key", "ownership"],
    "披露": ["disclosure", "transparency", "risk"],
    "人工复核": ["human", "hitl", "accountability", "verification"],
    "隐私": ["privacy", "pdpo", "data", "confidential", "leak"],
    "外汇": ["fx", "foreign", "exchange", "safe", "quota", "smurfing"],
    "拼单": ["smurfing", "quota", "personal", "fx"],
    "私募": ["private", "fund", "qdlp", "qdie", "odi"],
    "地产": ["real", "estate", "restricted", "odi"],
    "稳定币": ["stablecoin", "tokenised", "hkma"],
    "跨境": ["cross-border", "outbound", "odi", "qdii", "qdlp", "qdie"],
    "分销": ["distribution", "distributing", "intermediaries", "sale"],
}


def tokenize(text: str, expand_synonyms: bool = False) -> list[str]:
    text_lower = text.lower()
    en_tokens = re.findall(r"[a-z0-9][a-z0-9\-_]{1,}", text_lower)
    cjk_chars = re.findall(r"[\u4e00-\u9fff]", text_lower)
    cjk_bigrams = [
        cjk_chars[i] + cjk_chars[i + 1] for i in range(len(cjk_chars) - 1)
    ]
    tokens = en_tokens + cjk_chars + cjk_bigrams

    if expand_synonyms:
        for zh_term, en_list in BILINGUAL_SYNONYMS.items():
            if zh_term in text_lower:
                tokens.extend(en_list)
    return tokens


class BilingualBM25Retriever:
    def __init__(self, chunks: list[dict[str, Any]], k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = chunks
        self.k1 = k1
        self.b = b
        self.doc_tokens = [
            tokenize(
                f"{c.get('regulator', '')} {c.get('doc_name', '')} "
                # chunk["context"] (section heading) is deliberately NOT indexed: tested
                # 2026-12-02, no gain on cases 1/3 and slightly worse on case 4.
                f"{c.get('section_or_page', '')} {c.get('text', '')}",
                expand_synonyms=False,
            )
            for c in chunks
        ]
        self.doc_freqs: Counter[str] = Counter()
        for toks in self.doc_tokens:
            for term in set(toks):
                self.doc_freqs[term] += 1
        self.avg_dl = (
            sum(len(t) for t in self.doc_tokens) / len(self.doc_tokens)
            if self.doc_tokens
            else 1.0
        )

    @classmethod
    def from_disk(cls, path: Path = CHUNKS_PATH) -> "BilingualBM25Retriever":
        if not path.exists():
            raise FileNotFoundError(
                f"Chunks file not found at {path}. Run `python src/ingest.py` first."
            )
        chunks = json.loads(path.read_text(encoding="utf-8"))
        return cls(chunks)

    def search(
        self,
        query: str,
        top_k: int = 5,
        regulator_filter: list[str] | None = None,
        split_subqueries: bool = True,
        regulator_weights: dict[str, float] | None = None,
    ) -> list[dict[str, Any]]:
        """Return top_k chunks for the query.

        Multi-topic scenarios (e.g. tokenisation + GenAI) let one topic dominate a
        single BM25 ranking. With split_subqueries, the best chunk for each clause of
        the scenario is guaranteed a slot first; remaining slots follow the
        full-query ranking.
        """
        full_ranking = self._rank(query, regulator_filter, regulator_weights)
        if not split_subqueries:
            return full_ranking[:top_k]

        selected: dict[str, dict[str, Any]] = {}
        for sub in split_into_subqueries(query):
            sub_ranking = self._rank(sub, regulator_filter, regulator_weights)
            if sub_ranking and len(selected) < top_k:
                selected.setdefault(sub_ranking[0]["chunk_id"], sub_ranking[0])
        for chunk in full_ranking:
            if len(selected) >= top_k:
                break
            selected.setdefault(chunk["chunk_id"], chunk)

        # Report full-query scores so the displayed ranking stays comparable.
        full_scores = {c["chunk_id"]: c["score"] for c in full_ranking}
        results = []
        for cid, chunk in selected.items():
            item = dict(chunk)
            item["score"] = full_scores.get(cid, 0.0)
            results.append(item)
        results.sort(key=lambda c: c["score"], reverse=True)
        return results

    def _rank(
        self,
        query: str,
        regulator_filter: list[str] | None = None,
        regulator_weights: dict[str, float] | None = None,
    ) -> list[dict[str, Any]]:
        q_tokens = tokenize(query, expand_synonyms=True)
        weights = regulator_weights or {}
        n_docs = len(self.chunks)
        scored: list[tuple[float, dict[str, Any]]] = []

        for chunk, toks in zip(self.chunks, self.doc_tokens):
            if regulator_filter and chunk.get("regulator") not in regulator_filter:
                continue
            tf_map = Counter(toks)
            dl = len(toks) or 1
            score = 0.0
            for term in q_tokens:
                df = self.doc_freqs.get(term, 0)
                if df == 0:
                    continue
                idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
                tf = tf_map.get(term, 0)
                if tf > 0:
                    denom = tf + self.k1 * (1 - self.b + self.b * (dl / self.avg_dl))
                    score += idf * (tf * (self.k1 + 1)) / denom
            # Footnotes are keyword-dense cross-references; keep them retrievable
            # but don't let them outrank the operative paragraphs.
            if chunk.get("section_or_page") == "Footnotes":
                score *= 0.5
            # Routing (see routing.py): documents from a regulator that does not
            # supervise the firm are removed (weight 0) or down-weighted.
            score *= weights.get(chunk.get("regulator", ""), 1.0)
            if score > 0:
                enriched = dict(chunk)
                enriched["score"] = round(score, 4)
                scored.append((score, enriched))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored]


# Generic request phrases ("请帮我做初步合规风险筛查") carry no topic and only add noise.
_GENERIC_REQUEST = re.compile(r"^(请|please)|筛查|screening", re.IGNORECASE)


def split_into_subqueries(query: str, min_chars: int = 6) -> list[str]:
    """Split a scenario into clause-level sub-queries on CN/EN punctuation."""
    parts = re.split(r"[。；;！!？?\n，,]", query)
    return [
        p.strip()
        for p in parts
        if len(p.strip()) >= min_chars and not _GENERIC_REQUEST.search(p.strip())
    ]


def expand_to_documents(
    results: list[dict[str, Any]],
    all_chunks: list[dict[str, Any]],
    max_docs: int = 2,
    max_doc_chars: int = 25_000,
) -> list[dict[str, Any]]:
    """Approach 1 ("parent-document" retrieval): for the top-ranked short documents,
    hand the model the whole document instead of a few chunks.

    Rationale: a compliance officer reads the whole circular once it is clearly
    relevant, including paragraphs the business never mentioned (e.g. prior
    consultation). Long documents (e.g. 61-page guidelines) stay chunk-level.
    """
    doc_sizes: dict[str, int] = {}
    for c in all_chunks:
        doc_sizes[c["doc_id"]] = doc_sizes.get(c["doc_id"], 0) + len(c["text"])

    expand: list[str] = []
    for c in results:  # results are ranked, so the first docs seen are the best
        d = c["doc_id"]
        if d not in expand and doc_sizes[d] <= max_doc_chars and len(expand) < max_docs:
            expand.append(d)

    expanded = [c for d in expand for c in all_chunks if c["doc_id"] == d]
    others = [c for c in results if c["doc_id"] not in expand]
    return expanded + others


def format_chunks_for_prompt(chunks: list[dict[str, Any]]) -> str:
    if not chunks:
        return "（无匹配条款片段）"
    blocks: list[str] = []
    for c in chunks:
        blocks.append(
            "\n".join(
                [
                    "---",
                    f"Chunk ID: {c['chunk_id']}",
                    f"Regulator: {c['regulator']}",
                    f"Document: {c['doc_name']}",
                    f"Section / Page: {c['section_or_page']}",
                    f"Source URL: {c.get('source_url', 'N/A')}",
                    "Content:",
                    c["text"],
                ]
            )
        )
    return "\n".join(blocks)
