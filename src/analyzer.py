"""Compliance analysis pipeline: retrieve clauses, assemble prompt, and run dry_run / hkubs_gateway / ollama / openai_compat."""

from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator

import requests

from query_rewrite import generate_queries, multi_query_search
from retriever import BilingualBM25Retriever, format_chunks_for_prompt
from routing import detect_firm_regulator, regulator_weights

# HKUBS gateway rejects prompts over 32,000 characters (gateway policy); keep a margin.
MAX_PROMPT_CHARS = {"hkubs_gateway": 30_000}

BASE_DIR = Path(__file__).resolve().parent.parent
SYSTEM_PROMPT_PATH = BASE_DIR / "prompts" / "compliance_system.md"
USER_PROMPT_PATH = BASE_DIR / "prompts" / "compliance_user.md"
DOTENV_PATH = BASE_DIR / ".env"

# Offline switch for the retrieval helpers (query rewrite, section routing, rerank). They
# read their caches first and only call the gateway on a cache miss; when this is set,
# a miss raises instead, and retrieve() records the fallback. A ContextVar (not an env
# var) so one Streamlit session going offline cannot affect another thread.
_GATEWAY_BLOCKED: ContextVar[bool] = ContextVar("gateway_blocked", default=False)


class GatewayBlocked(RuntimeError):
    """Raised instead of a gateway call while offline retrieval is on."""


@contextmanager
def gateway_blocked(active: bool = True) -> Iterator[None]:
    token = _GATEWAY_BLOCKED.set(active)
    try:
        yield
    finally:
        _GATEWAY_BLOCKED.reset(token)


def load_dotenv_if_present(path: Path = DOTENV_PATH) -> None:
    """Zero-dependency .env loader (does not overwrite existing OS env vars)."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_prompts() -> tuple[str, str]:
    system_prompt = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    user_template = USER_PROMPT_PATH.read_text(encoding="utf-8")
    return system_prompt, user_template


def call_hkubs_gateway(
    system_prompt: str,
    user_prompt: str,
    model: str = "",
    max_tokens: int = 2000,
) -> tuple[str, str]:
    """Call HKU Business School MSc GenAI Gateway via official `hkubs-genai` SDK."""
    if _GATEWAY_BLOCKED.get():
        raise GatewayBlocked("offline retrieval: cache miss, gateway call blocked")
    load_dotenv_if_present()
    api_key = os.getenv("HKU_GATEWAY_API_KEY", "").strip()
    if not api_key or api_key == "hku_live_your_key_here":
        raise RuntimeError(
            "HKU_GATEWAY_API_KEY is not configured. Copy .env.example to .env and set "
            "HKU_GATEWAY_API_KEY, or run `$env:HKU_GATEWAY_API_KEY = 'hku_live_...'` in PowerShell."
        )

    try:
        from hkubs_genai import GenAIClient  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "The official `hkubs-genai` SDK is not installed. "
            "Install it with: pip install hkubs-genai (or uv add hkubs-genai)"
        ) from exc

    base_url = os.getenv("HKU_GATEWAY_BASE_URL", "").strip()
    client = GenAIClient(base_url=base_url) if base_url else GenAIClient()

    selected_model = (model or os.getenv("HKU_GATEWAY_MODEL", "")).strip()
    if not selected_model:
        models = client.available_models()
        if not models:
            raise RuntimeError("No models are enabled for this HKU_GATEWAY_API_KEY.")
        selected_model = models[0]

    # Note: Models marked "Tuning: not adjustable" reject temperature/top_p (and sometimes override).
    # Pass only max_tokens first, and fall back cleanly with no override if rejected.
    safe_max_tokens = min(max(256, max_tokens), 4096)
    try:
        result = client.complete(
            user_prompt,
            model=selected_model,
            system_message=system_prompt,
            output_format="markdown",
            override={"max_tokens": safe_max_tokens},
        )
    except Exception as exc:
        if "PARAMETER_NOT_SUPPORTED" in str(exc):
            result = client.complete(
                user_prompt,
                model=selected_model,
                system_message=system_prompt,
                output_format="markdown",
            )
        else:
            raise
    return str(result).strip(), selected_model


def call_ollama(system_prompt: str, user_prompt: str, model: str = "qwen3:4b") -> str:
    load_dotenv_if_present()
    url = os.getenv("OLLAMA_URL", "http://localhost:11434/api/chat")
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
        "options": {"temperature": 0.1},
    }
    resp = requests.post(url, json=payload, timeout=180)
    resp.raise_for_status()
    data = resp.json()
    return data.get("message", {}).get("content", "").strip()


def call_openai_compat(system_prompt: str, user_prompt: str, model: str) -> str:
    load_dotenv_if_present()
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY environment variable is not set. "
            "Set it explicitly in .env or PowerShell before using --mode openai_compat."
        )
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.1,
    }
    resp = requests.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=120)
    resp.raise_for_status()
    data = resp.json()
    return data["choices"][0]["message"]["content"].strip()


def retrieve(
    retriever: BilingualBM25Retriever,
    scenario: str,
    top_k: int,
    regulator_filter: list[str] | None = None,
    strategy: str = "routed_sections_rerank",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Pick the evidence chunks for a scenario. Returns (chunks, retrieval_info).

    "routed_sections_rerank" (default, best on the eval set, see LEARNING_LOG 2026-12-02):
      1. deterministic rules decide the firm's regulator; the other regulator's
         documents are down-weighted x0.3 (routing.py);
      2. the gateway LLM rewrites the scenario into English compliance queries
         (cached per scenario);
      3. per-query BM25 rankings are fused with reciprocal rank fusion -> top 24;
      4. the gateway LLM picks guideline sections from their headings and the top-2
         chunks of each picked section are added to the pool (section_route.py);
      5. the gateway LLM reranks the pool and top_k are kept (rerank.py).
    "routed_rerank": steps 1-3 (top 30) and 5, without section routing.
    "routed": steps 1-3 only, keeping top_k.
    If step 2 fails (no network / key / quota), fall back to single-query BM25 with
    the same routing; if step 4 fails, skip it; if step 5 fails, keep the coarse
    order. Each reason is recorded in retrieval_info instead of failing the run.
    "baseline": the original single-query BM25 (kept for comparison).
    """
    firm = detect_firm_regulator(scenario)
    weights = regulator_weights(firm, "soft")
    info: dict[str, Any] = {"strategy": strategy, "firm_regulator": firm, "queries": []}

    if strategy == "baseline":
        chunks = retriever.search(scenario, top_k=top_k, regulator_filter=regulator_filter)
    else:
        # "routed_rerank": coarse top-30, then the LLM reranker keeps top_k (rerank.py).
        # "routed_sections_rerank": coarse top-24 PLUS the top-2 chunks of each section
        # the LLM picks from guideline headings (section_route.py), then rerank.
        sections = strategy == "routed_sections_rerank"
        coarse_k = {"routed_rerank": max(top_k, 30), "routed_sections_rerank": max(top_k, 24)}.get(
            strategy, top_k
        )
        try:
            info["queries"] = generate_queries(scenario)
            chunks = multi_query_search(retriever, info["queries"], coarse_k, weights, merge="rrf")
        except Exception as exc:  # noqa: BLE001 - degrade gracefully, report why
            info["strategy"] = "routed_fallback_bm25"
            info["fallback_reason"] = f"{type(exc).__name__}: {str(exc)[:200]}"
            chunks = retriever.search(scenario, top_k=top_k, regulator_weights=weights)
        if sections and info["strategy"] == strategy:
            try:
                from section_route import catalog, pick_sections, section_candidates

                cat = catalog(retriever.chunks, {firm} if firm else None)
                info["sections"] = pick_sections(scenario, cat)["sections"]
                pool = {c["chunk_id"]: c for c in chunks}
                for group in section_candidates(retriever, info["queries"], info["sections"], weights):
                    for c in group[:2]:
                        pool.setdefault(c["chunk_id"], c)
                chunks = list(pool.values())
            except Exception as exc:  # noqa: BLE001 - sections are an add-on; keep going
                info["sections_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        if info["strategy"] in ("routed_rerank", "routed_sections_rerank"):
            try:
                from rerank import rerank

                chunks, rr_info = rerank(scenario, chunks, top_k, excerpt_chars=600 if sections else 700)
                info.update(rr_info)
            except Exception as exc:  # noqa: BLE001
                info["strategy"] = "routed_rerank_failed_using_coarse"
                info["fallback_reason"] = f"{type(exc).__name__}: {str(exc)[:200]}"
                chunks = chunks[:top_k]
        if regulator_filter:  # user-selected filter in the web UI
            chunks = [c for c in chunks if c.get("regulator") in regulator_filter]
    return chunks, info


def fit_to_budget(
    chunks: list[dict[str, Any]],
    system_prompt: str,
    user_template: str,
    scenario: str,
    max_chars: int | None,
) -> tuple[list[dict[str, Any]], str, int]:
    """Drop lowest-ranked chunks until system + user prompt fit max_chars.

    Returns (kept_chunks, user_prompt, n_dropped). Chunks arrive ranked best-first.
    """
    kept = list(chunks)
    while True:
        user_prompt = user_template.format(
            retrieved_chunks=format_chunks_for_prompt(kept), business_scenario=scenario
        )
        if max_chars is None or len(system_prompt) + len(user_prompt) <= max_chars or not kept:
            return kept, user_prompt, len(chunks) - len(kept)
        kept.pop()


def build_dry_run_report(
    scenario: str,
    chunks: list[dict[str, Any]],
    user_prompt: str,
    info: dict[str, Any] | None = None,
) -> str:
    info = info or {}
    lines = [
        "# [Dry-Run 检索与溯源预览报告]",
        "",
        "> 当前为 `dry_run` 模式：不生成报告，只展示检索结果。"
        "（`routed` 检索会调用一次 gateway 生成检索问题，测试场景已缓存。）"
        "切换到 `hkubs_gateway`、`ollama` 或 `openai_compat` 即可生成完整合规报告。",
        "",
        "## 输入业务场景",
        f"> {scenario}",
        "",
        "## 检索路径",
        f"- 检索策略：`{info.get('strategy', 'unknown')}`",
        f"- 判定的机构监管者：`{info.get('firm_regulator') or '场景未说明'}`"
        "（另一监管者的文件分数 ×0.3）",
    ]
    if info.get("fallback_reason"):
        lines.append(f"- ⚠️ 已退回单条 BM25 检索，原因：`{info['fallback_reason']}`")
    if info.get("sections"):
        lines.append("- 按标题选中的指引小节：" + "、".join(f"`{s}`" for s in info["sections"]))
    if "llm_picked" in info:
        lines.append(
            f"- 精排：LLM 从粗排候选（默认策略最多 36 条）中挑选并排序 {info['llm_picked']} 条"
            f"（编造的 ID {len(info.get('invented_ids', []))} 个，已丢弃）"
        )
    if info.get("dropped_for_budget"):
        lines.append(f"- ⚠️ 为满足字数上限，删去了排名最低的 {info['dropped_for_budget']} 条条款")
    if info.get("queries"):
        lines.append("- LLM 生成的检索问题：")
        lines.extend(f"  - {q}" for q in info["queries"])
    lines.extend(
        [
            "",
            f"## 命中的监管条款（Top {len(chunks)}，按融合排名）",
            "| 排名 | Chunk ID | 监管机构 | 文件与章节 | 单条检索 BM25 分数 |",
            "| :---: | :--- | :--- | :--- | :---: |",
        ]
    )
    for rank, c in enumerate(chunks, start=1):
        lines.append(
            f"| {rank} | `{c['chunk_id']}` | {c['regulator']} | "
            f"{c['doc_name']} — {c['section_or_page']} | {c.get('score', '—')} |"
        )
    lines.extend(
        [
            "",
            "## 拼装后的 User Prompt 预览（可直接复制测试）",
            "```markdown",
            user_prompt,
            "```",
        ]
    )
    return "\n".join(lines)


def analyze_scenario(
    scenario: str,
    top_k: int = 10,
    mode: str = "dry_run",
    model: str = "",
    regulator_filter: list[str] | None = None,
    retrieval: str = "routed_sections_rerank",
    offline_retrieval: bool = False,
) -> dict[str, Any]:
    """offline_retrieval=True: retrieval helpers use their caches only, never the gateway
    (preset cases hit the cache and get the full pipeline; a new scenario degrades to
    routed single-query BM25, with the reason in retrieval_info). Report generation in
    a live mode is unaffected."""
    retriever = BilingualBM25Retriever.from_disk()
    with gateway_blocked(offline_retrieval):
        chunks, info = retrieve(retriever, scenario, top_k, regulator_filter, strategy=retrieval)
    info["offline_retrieval"] = offline_retrieval
    system_prompt, user_template = load_prompts()
    chunks, user_prompt, dropped = fit_to_budget(
        chunks, system_prompt, user_template, scenario, MAX_PROMPT_CHARS.get(mode)
    )
    info["dropped_for_budget"] = dropped
    info["prompt_chars"] = len(system_prompt) + len(user_prompt)

    if mode == "dry_run":
        report = build_dry_run_report(scenario, chunks, user_prompt, info)
        used_model = "none"
    elif mode == "hkubs_gateway":
        report, used_model = call_hkubs_gateway(system_prompt, user_prompt, model=model)
    elif mode == "ollama":
        used_model = model or "qwen3:4b"
        report = call_ollama(system_prompt, user_prompt, model=used_model)
    elif mode == "openai_compat":
        used_model = model or "gpt-4o-mini"
        report = call_openai_compat(system_prompt, user_prompt, model=used_model)
    else:
        raise ValueError(
            f"Unsupported mode: {mode}. Use dry_run | hkubs_gateway | ollama | openai_compat."
        )

    # "No Citation, No Claim", enforced after generation: every cited ID must be in the
    # evidence this report was given. Skipped in dry_run (its output IS the prompt).
    citation_check = None
    if mode != "dry_run":
        from citations import check_citations, format_check

        firm = info.get("firm_regulator")
        other = {"SFC": "HKMA", "HKMA": "SFC"}.get(firm or "")
        other_docs = {c["doc_id"] for c in retriever.chunks if other and c.get("regulator") == other}
        model_text = report  # checks read the model output only, not blocks we append
        citation_check = check_citations(model_text, chunks, other_docs)
        report = report + "\n" + format_check(citation_check, firm)

        # Applicability guard (applicability_rules.py): a cited paragraph can be real and
        # still be applied to the wrong situation. Advisory only; a bug here must never
        # cost the user the report, so failures are reported instead of raised.
        try:
            from applicability_rules import check_applicability, format_applicability

            info["applicability_warnings"] = check_applicability(
                scenario, model_text, {c["chunk_id"] for c in chunks}
            )
            report = report + "\n" + format_applicability(info["applicability_warnings"])
        except Exception as exc:  # noqa: BLE001
            info["applicability_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
            report = report + f"\n\n> ⚠️ 适用性检查未能运行：`{info['applicability_error']}`"

    return {
        "scenario": scenario,
        "mode": mode,
        "model": used_model,
        "retrieved_chunks": chunks,
        "retrieval_info": info,
        "citation_check": citation_check,
        "report_markdown": report,
    }
