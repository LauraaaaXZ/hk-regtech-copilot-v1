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


# --- Long guidelines (SFC AML/CFT Guideline, Code of Conduct, HKMA AML-2) -----------
# These number paragraphs hierarchically ("4.10.3") instead of "1. 2. 3.".
_PARA_MARK = re.compile(r"(?m)^[ \t]*(\d{1,2}(?:\.\d{1,2}){1,3})\.?[ \t]*(?:\n|[ \t]+(?=[A-Z(]))")
# Running headers/footers: bare page numbers ("58", "13d", "- 29 -") and dates ("July 2012").
_HEADER_LINE = re.compile(
    r"(?m)^[ \t]*(?:[-–]?[ \t]*\d{1,3}[a-z]{0,2}[ \t]*[-–]?|"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)[ \t]+\d{4})[ \t]*$"
)


def _para_key(pid: str) -> tuple[int, ...]:
    return tuple(int(x) for x in pid.split("."))


def _longest_increasing(marks: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    """Longest increasing subsequence of paragraph IDs (O(n^2), n ~ a few hundred).

    Greedy "keep if larger than the last one" breaks on a single stray cross-reference
    like "12.3" at a line start: every real paragraph after it would be smaller and
    dropped. LIS keeps the longest consistent run instead.
    """
    n = len(marks)
    best = [1] * n
    prev = [-1] * n
    for i in range(n):
        for j in range(i):
            if _para_key(marks[j][0]) < _para_key(marks[i][0]) and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
    i = max(range(n), key=best.__getitem__) if n else -1
    out = []
    while i != -1:
        out.append(marks[i])
        i = prev[i]
    return out[::-1]


def chunk_guideline_pdf(
    pdf_path: Path, meta: dict[str, Any], max_chars: int = 1600
) -> list[dict[str, Any]]:
    """Chunk a long guideline by its own hierarchical paragraph numbers.

    1. Clean each page (drop running headers/page numbers); skip table-of-contents
       pages (many paragraph marks with very little text between them).
    2. Find paragraph marks at line starts; keep the longest increasing run (LIS).
    3. Group consecutive paragraphs of the same section (e.g. 4.10.x) up to max_chars,
       so chunk IDs like "#para4.10.2-4.10.3" map back to official paragraph numbers.
    4. Pages after the last numbered paragraph (appendices, schedules that restart
       numbering) fall back to page-level chunks, so nothing is silently lost.
    """
    import pymupdf  # type: ignore

    doc = pymupdf.open(pdf_path)
    pages: list[str] = []
    for page in doc:
        raw_text = page.get_text("text")
        # Table-of-contents pages: every entry carries its own page-number line, so
        # bare-number lines make up 20-30% of lines (body pages: ~2%, the footer).
        lines = [ln for ln in raw_text.splitlines() if ln.strip()]
        bare = sum(bool(re.fullmatch(r"\s*\d{1,3}[a-z]{0,2}\s*", ln)) for ln in lines)
        is_toc = bare / max(len(lines), 1) > 0.15
        pages.append("" if is_toc else _HEADER_LINE.sub("", raw_text))
    doc.close()

    # Concatenate pages, remembering where each page starts.
    full, starts = "", []
    for t in pages:
        starts.append(len(full))
        full += t + "\n"

    def page_of(pos: int) -> int:
        return max(i for i, s in enumerate(starts) if s <= pos) + 1

    raw = [(m.group(1), m.start(), m.end()) for m in _PARA_MARK.finditer(full)]
    marks = _longest_increasing(raw)
    if not marks:
        return chunk_pdf(pdf_path, meta)

    base = {
        "doc_id": meta["doc_id"],
        "regulator": meta["regulator"],
        "doc_name": meta["doc_name"],
        "effective_date": meta.get("effective_date", ""),
        "source_url": meta.get("source_url", ""),
        "status": meta.get("status", "official_pdf"),
    }
    paras = []  # (pid, page, text)
    for i, (pid, start, end) in enumerate(marks):
        stop = marks[i + 1][1] if i + 1 < len(marks) else len(full)
        body = re.sub(r"\s+", " ", full[end:stop]).strip()
        paras.append((pid, page_of(start), body))

    # The last paragraph runs to the end of the text; cut it at the next page break
    # if it is far longer than a normal paragraph (appendix pages follow).
    tail_start = None
    last_pid, last_page, last_body = paras[-1]
    if len(last_body) > 3 * max_chars:
        tail_start = last_page  # pages after this become page chunks
        stop = starts[last_page] if last_page < len(starts) else len(full)
        paras[-1] = (last_pid, last_page, re.sub(r"\s+", " ", full[marks[-1][2]:stop]).strip())

    # Split single paragraphs far over the limit (tables, long lists) into parts that
    # keep the official paragraph ID, e.g. "5.6" -> "5.6" part 1, part 2.
    split: list[tuple[str, int, str]] = []
    for pid, page, body in paras:
        if len(body) <= 2 * max_chars:
            split.append((pid, page, body))
            continue
        words, buf = body.split(" "), ""
        for w in words:
            if len(buf) + len(w) > max_chars and buf:
                split.append((pid, page, buf.strip()))
                buf = ""
            buf += w + " "
        if buf.strip():
            split.append((pid, page, buf.strip()))
    paras = split
    ids = [p[0] for p in paras]

    chunks: list[dict[str, Any]] = []
    group: list[tuple[str, int, str]] = []
    part_no: dict[str, int] = {}

    def chapter(pid: str) -> str:
        return pid.split(".")[0]

    def is_heading(i: int) -> bool:
        # "4.10" followed by "4.10.1": a sub-section heading, start a new chunk there.
        return i + 1 < len(ids) and ids[i + 1].startswith(ids[i] + ".")

    # Section titles for contextual retrieval: "4.11" -> "Politically exposed persons
    # (PEPs) ...". A paragraph like 4.11.7 never repeats its section's name, so without
    # this it can't match a query about PEPs by keywords alone.
    headings = {
        paras[i][0]: paras[i][2][:120]
        for i in range(len(paras))
        if paras[i][0].count(".") == 1 and is_heading(i)
    }

    def flush() -> None:
        first, last = group[0][0], group[-1][0]
        span = first if first == last else f"{first}-{last}"
        chunk_id = f"{meta['doc_id']}#para{span}"
        label = f"Para {span}"
        if first == last and ids.count(first) > 1:  # one part of a split paragraph
            part_no[first] = part_no.get(first, 0) + 1
            chunk_id += f"_part{part_no[first]}"
            label += f" (part {part_no[first]})"
        section_id = ".".join(first.split(".")[:2])
        chunks.append(
            {
                **base,
                "chunk_id": chunk_id,
                "section_or_page": f"{label} (p.{group[0][1]})",
                # Indexed for retrieval only; not sent to the model (prompt size cap).
                "context": f"{section_id} {headings[section_id]}" if section_id in headings else "",
                "text": "\n".join(f"{pid} {body}" for pid, _, body in group),
            }
        )

    for i, p in enumerate(paras):
        size = sum(len(b) for _, _, b in group)
        if group and (
            chapter(p[0]) != chapter(group[0][0])
            or is_heading(i)
            or ids.count(p[0]) > 1  # split parts stay one per chunk
            or ids.count(group[-1][0]) > 1
            or size + len(p[2]) > max_chars
        ):
            flush()
            group = []
        group.append(p)
    if group:
        flush()

    # Fallback for appendix / schedule pages after the numbered body.
    if tail_start is not None:
        for pno in range(tail_start + 1, len(pages) + 1):
            body = re.sub(r"\s+", " ", pages[pno - 1]).strip()
            if len(body) > 80:
                chunks.append(
                    {
                        **base,
                        "chunk_id": f"{meta['doc_id']}#P{pno}-C1",
                        "section_or_page": f"Page {pno}",
                        "text": body,
                    }
                )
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

        if ext == ".pdf" and meta.get("chunking") == "guideline_paras":
            doc_chunks = chunk_guideline_pdf(file_path, meta)
        elif ext == ".pdf":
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
