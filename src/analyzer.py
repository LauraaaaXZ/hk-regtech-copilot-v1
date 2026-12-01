"""Compliance analysis pipeline: retrieve clauses, assemble prompt, and run dry_run / hkubs_gateway / ollama / openai_compat."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import requests

from retriever import BilingualBM25Retriever, format_chunks_for_prompt

BASE_DIR = Path(__file__).resolve().parent.parent
SYSTEM_PROMPT_PATH = BASE_DIR / "prompts" / "compliance_system.md"
USER_PROMPT_PATH = BASE_DIR / "prompts" / "compliance_user.md"
DOTENV_PATH = BASE_DIR / ".env"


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


def build_dry_run_report(scenario: str, chunks: list[dict[str, Any]], user_prompt: str) -> str:
    lines = [
        "# [Dry-Run 检索与溯源预览报告]",
        "",
        "> 当前为 `dry_run` 离线校验模式（未调用 LLM）。切换到 `hkubs_gateway`（港大商学院 GenAI Gateway）、`ollama` 或 `openai_compat` 即可生成完整合规报告。",
        "",
        "## 输入业务场景",
        f"> {scenario}",
        "",
        f"## 命中的监管条款（Top {len(chunks)}）",
        "| 排名 | Chunk ID | 监管机构 | 文件与章节 | BM25 分数 |",
        "| :---: | :--- | :--- | :--- | :---: |",
    ]
    for rank, c in enumerate(chunks, start=1):
        lines.append(
            f"| {rank} | `{c['chunk_id']}` | {c['regulator']} | "
            f"{c['doc_name']} — {c['section_or_page']} | {c['score']} |"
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
    top_k: int = 5,
    mode: str = "dry_run",
    model: str = "",
    regulator_filter: list[str] | None = None,
) -> dict[str, Any]:
    retriever = BilingualBM25Retriever.from_disk()
    chunks = retriever.search(scenario, top_k=top_k, regulator_filter=regulator_filter)
    system_prompt, user_template = load_prompts()
    formatted_chunks = format_chunks_for_prompt(chunks)
    user_prompt = user_template.format(
        retrieved_chunks=formatted_chunks,
        business_scenario=scenario,
    )

    if mode == "dry_run":
        report = build_dry_run_report(scenario, chunks, user_prompt)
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

    return {
        "scenario": scenario,
        "mode": mode,
        "model": used_model,
        "retrieved_chunks": chunks,
        "report_markdown": report,
    }
