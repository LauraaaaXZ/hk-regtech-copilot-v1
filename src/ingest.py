"""Ingest raw regulatory documents (.pdf, .md, .txt) into section/page-level chunks with metadata."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw_docs"
PROCESSED_DIR = DATA_DIR / "processed"
MANIFEST_PATH = DATA_DIR / "manifest.json"
OUTPUT_CHUNKS_PATH = PROCESSED_DIR / "chunks.json"


def load_manifest() -> dict[str, dict[str, Any]]:
    if not MANIFEST_PATH.exists():
        return {}
    entries = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    return {item["filename"]: item for item in entries}


def chunk_markdown(text: str, meta: dict[str, Any]) -> list[dict[str, Any]]:
    """Split markdown by level-2 headings (## ...) to preserve regulatory sections."""
    sections = re.split(r"(?m)^##\s+", text)
    chunks: list[dict[str, Any]] = []
    idx = 0
    for sec in sections:
        cleaned = sec.strip()
        if not cleaned or cleaned.startswith("# "):
            continue
        idx += 1
        lines = cleaned.splitlines()
        heading = lines[0].strip()
        body = "\n".join(lines[1:]).strip() or heading
        chunks.append(
            {
                "chunk_id": f"{meta['doc_id']}#S{idx}",
                "doc_id": meta["doc_id"],
                "regulator": meta["regulator"],
                "doc_name": meta["doc_name"],
                "effective_date": meta.get("effective_date", ""),
                "source_url": meta.get("source_url", ""),
                "status": meta.get("status", "unknown"),
                "section_or_page": heading,
                "text": body,
            }
        )
    return chunks


def chunk_numbered_text(
    text: str, meta: dict[str, Any], max_chars: int = 1600
) -> list[dict[str, Any]]:
    """Split circular text on its numbered paragraphs ("1. ", "2. ", ...).

    Only accepts numbers in strict sequence, so stray list items inside a paragraph
    don't start a new one. Consecutive short paragraphs are grouped up to max_chars
    and labelled "Para a-b" so citations map back to the official paragraph numbers.
    """
    starts: list[tuple[int, int]] = []  # (paragraph number, char offset)
    expected = 1
    for m in re.finditer(r"(?m)^(\d{1,3})\.\s", text):
        if int(m.group(1)) == expected:
            starts.append((expected, m.start()))
            expected += 1
    if not starts:
        return []

    paras = []
    for i, (num, pos) in enumerate(starts):
        end = starts[i + 1][1] if i + 1 < len(starts) else len(text)
        paras.append((num, re.sub(r"\n{3,}", "\n\n", text[pos:end]).strip()))

    # Footnotes ("1 See ...", "7 Please also refer ...") trail the last paragraph;
    # split them off so their keywords don't inflate that paragraph's score.
    footnotes = ""
    last_num, last_body = paras[-1]
    fn = re.search(r"(?m)^\d{1,2} \S", last_body)
    if fn:
        paras[-1] = (last_num, last_body[: fn.start()].strip())
        footnotes = last_body[fn.start():].strip()

    chunks: list[dict[str, Any]] = []
    group: list[tuple[int, str]] = []

    def flush() -> None:
        first, last = group[0][0], group[-1][0]
        label = f"Para {first}" if first == last else f"Para {first}-{last}"
        chunks.append(
            {
                "chunk_id": f"{meta['doc_id']}#para{first}" + (f"-{last}" if last != first else ""),
                "doc_id": meta["doc_id"],
                "regulator": meta["regulator"],
                "doc_name": meta["doc_name"],
                "effective_date": meta.get("effective_date", ""),
                "source_url": meta.get("source_url", ""),
                "status": meta.get("status", "official_text"),
                "section_or_page": label,
                "text": "\n\n".join(p for _, p in group),
            }
        )

    for num, body in paras:
        if group and sum(len(p) for _, p in group) + len(body) > max_chars:
            flush()
            group = []
        group.append((num, body))
    if group:
        flush()
    if footnotes:
        chunks.append(
            {
                **{k: v for k, v in chunks[-1].items() if k not in ("chunk_id", "section_or_page", "text")},
                "chunk_id": f"{meta['doc_id']}#footnotes",
                "section_or_page": "Footnotes",
                "text": footnotes,
            }
        )
    return chunks


def chunk_pdf(pdf_path: Path, meta: dict[str, Any], max_chars: int = 1600) -> list[dict[str, Any]]:
    """Extract PDF pages using PyMuPDF (pymupdf) and split oversized pages cleanly."""
    try:
        import pymupdf  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "PyMuPDF is required to parse PDFs. Install with: pip install pymupdf"
        ) from exc

    doc = pymupdf.open(pdf_path)
    chunks: list[dict[str, Any]] = []
    for page_num, page in enumerate(doc, start=1):
        raw_text = page.get_text("text").strip()
        if not raw_text:
            continue
        paragraphs = [p.strip() for p in re.split(r"\n{2,}", raw_text) if p.strip()]
        buf: list[str] = []
        buf_len = 0
        part = 0
        for para in paragraphs:
            if buf and buf_len + len(para) > max_chars:
                part += 1
                chunks.append(
                    {
                        "chunk_id": f"{meta['doc_id']}#P{page_num}-C{part}",
                        "doc_id": meta["doc_id"],
                        "regulator": meta["regulator"],
                        "doc_name": meta["doc_name"],
                        "effective_date": meta.get("effective_date", ""),
                        "source_url": meta.get("source_url", ""),
                        "status": meta.get("status", "official_pdf"),
                        "section_or_page": f"Page {page_num} (Part {part})",
                        "text": "\n\n".join(buf),
                    }
                )
                buf = [para]
                buf_len = len(para)
            else:
                buf.append(para)
                buf_len += len(para)
        if buf:
            part += 1
            suffix = f" (Part {part})" if part > 1 else ""
            chunks.append(
                {
                    "chunk_id": f"{meta['doc_id']}#P{page_num}-C{part}",
                    "doc_id": meta["doc_id"],
                    "regulator": meta["regulator"],
                    "doc_name": meta["doc_name"],
                    "effective_date": meta.get("effective_date", ""),
                    "source_url": meta.get("source_url", ""),
                    "status": meta.get("status", "official_pdf"),
                    "section_or_page": f"Page {page_num}{suffix}",
                    "text": "\n\n".join(buf),
                }
            )
    doc.close()
    return chunks


def run_ingest() -> list[dict[str, Any]]:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    all_chunks: list[dict[str, Any]] = []

    if not RAW_DIR.exists():
        raise FileNotFoundError(f"Raw docs directory not found: {RAW_DIR}")

    for file_path in sorted(RAW_DIR.iterdir()):
        if not file_path.is_file():
            continue
        ext = file_path.suffix.lower()
        if ext not in {".pdf", ".md", ".txt"}:
            continue

        meta = manifest.get(
            file_path.name,
            {
                "doc_id": file_path.stem.upper()[:18],
                "regulator": "Unspecified",
                "doc_name": file_path.stem,
                "effective_date": "",
                "source_url": "",
                "status": "unregistered",
            },
        )

        if ext == ".pdf":
            doc_chunks = chunk_pdf(file_path, meta)
        else:
            text = file_path.read_text(encoding="utf-8")
            # chunk_markdown treats heading-less text as one giant section, so only
            # use it when the file actually has ## headings.
            if re.search(r"(?m)^##\s+", text):
                doc_chunks = chunk_markdown(text, meta)
            else:
                doc_chunks = chunk_numbered_text(text, meta)
            if not doc_chunks and text.strip():
                doc_chunks = [
                    {
                        "chunk_id": f"{meta['doc_id']}#S1",
                        "doc_id": meta["doc_id"],
                        "regulator": meta["regulator"],
                        "doc_name": meta["doc_name"],
                        "effective_date": meta.get("effective_date", ""),
                        "source_url": meta.get("source_url", ""),
                        "status": meta.get("status", "unknown"),
                        "section_or_page": "Full Text",
                        "text": text.strip(),
                    }
                ]

        all_chunks.extend(doc_chunks)
        print(f"[INGEST] {file_path.name} -> {len(doc_chunks)} chunks ({meta['regulator']})")

    OUTPUT_CHUNKS_PATH.write_text(
        json.dumps(all_chunks, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[DONE] Saved {len(all_chunks)} total chunks to {OUTPUT_CHUNKS_PATH}")
    return all_chunks


if __name__ == "__main__":
    run_ingest()
