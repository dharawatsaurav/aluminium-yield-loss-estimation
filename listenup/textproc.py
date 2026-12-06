"""Text extraction, cleaning and chunking for ListenUp.

Turns PDF / DOCX / TXT files into a list of "blocks" (headings and paragraphs),
then packs those blocks into ~800-1,200 character chunks that never cut a
sentence in half.
"""

from __future__ import annotations

import io
import math
import re
import statistics
import unicodedata
from collections import Counter

CHUNK_MIN = 800
CHUNK_MAX = 1200


class ExtractionError(Exception):
    """A problem the user should see (bad file, scanned PDF, ...)."""


# --------------------------------------------------------------------------
# Inline cleaning
# --------------------------------------------------------------------------

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_CITATION = re.compile(r"\[\d+(?:\s*[,–\-]\s*\d+)*\]")
_SPACE = re.compile(r"\s+")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?])")


def clean_inline(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("­", "")  # soft hyphen
    s = _CTRL.sub(" ", s)
    s = _CITATION.sub("", s)  # [12], [3, 4] reference markers sound bad aloud
    s = _SPACE.sub(" ", s).strip()
    s = _SPACE_BEFORE_PUNCT.sub(r"\1", s)
    return s


# --------------------------------------------------------------------------
# Line classification helpers
# --------------------------------------------------------------------------

_PAGE_NUM = re.compile(
    r"^(?:page\s*)?[-–—]?\s*\d{1,4}\s*[-–—]?"
    r"(?:\s*(?:of|/)\s*\d{1,4})?$",
    re.IGNORECASE,
)
_ROMAN = re.compile(r"^[ivxlc]{1,6}$", re.IGNORECASE)
_BULLET = re.compile(r"^(?:[•●▪◦–\-*·]|\(?[a-z0-9]{1,2}[.)])\s+", re.IGNORECASE)
_NUMBER_PREFIX = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?|[IVX]+\.|(?:chapter|section|part|appendix|exhibit)\s+[\w.]+[:.]?)\s+(?=\S)",
    re.IGNORECASE,
)
_MD_HEADING = re.compile(r"^#{1,6}\s+")
_SENTENCE_END = re.compile(r"[.!?:;\"”’')\]]$")
_SMALL_WORDS = {
    "a", "an", "the", "and", "or", "but", "of", "in", "on", "at", "to", "for",
    "by", "with", "vs", "vs.", "from", "as", "into", "via", "&", "per", "is",
}


def is_page_number(line: str) -> bool:
    s = line.strip()
    return bool(_PAGE_NUM.match(s) or _ROMAN.match(s))


def ends_sentence(line: str) -> bool:
    return bool(_SENTENCE_END.search(line.strip()))


def looks_like_heading(line: str) -> bool:
    s = line.strip()
    if _MD_HEADING.match(s):
        return True
    if not s or len(s) > 90:
        return False
    words = s.split()
    if len(words) > 14:
        return False
    letters = sum(c.isalpha() for c in s)
    if letters < 3 or letters < 0.5 * len(s.replace(" ", "")):
        return False
    if s[-1] in ".,;!" or s.endswith("..."):
        return False
    if not (s[0].isupper() or s[0].isdigit() or s[0] in "#"):
        return False
    m = _NUMBER_PREFIX.match(s)
    if m:
        # "1.2 Market overview" - but not "2019 was a good year for sales"
        rest = s[m.end():].split()
        return len(words) <= 12 and bool(rest) and rest[0][:1].isupper() and _title_ratio(rest) >= 0.5
    alpha = "".join(c for c in s if c.isalpha())
    if alpha.isupper() and len(alpha) >= 3:
        return True
    return _title_ratio(words) >= 0.75


def _title_ratio(words: list[str]) -> float:
    significant = [w for w in words if w.lower().strip("():,") not in _SMALL_WORDS and any(c.isalpha() for c in w)]
    if not significant:
        return 0.0
    caps = sum(1 for w in significant if w.lstrip("(\"'“‘")[:1].isupper())
    return caps / len(significant)


def _join_lines(lines: list[str]) -> str:
    """Join wrapped lines of one paragraph, fixing hyphenation at line ends."""
    out = ""
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        if not out:
            out = ln
        elif re.search(r"[A-Za-z]-$", out) and ln[:1].islower():
            out = out[:-1] + ln  # "exam-" + "ple" -> "example"
        else:
            out = out + " " + ln
    return clean_inline(out)


# --------------------------------------------------------------------------
# Lines -> blocks
# --------------------------------------------------------------------------

Block = dict  # {"type": "heading" | "para", "text": str}


def lines_to_blocks(lines: list[str], mode: str = "heuristic") -> list[Block]:
    """Group raw lines into heading / paragraph blocks.

    mode="heuristic": broken PDF-style lines; a paragraph ends at a blank line or
                      when a line ending a sentence is noticeably short.
    mode="blank":     paragraphs are separated by blank lines only.
    mode="line":      every non-empty line is its own paragraph.
    """
    nonempty = [ln.strip() for ln in lines if ln.strip()]
    median_len = statistics.median(len(ln) for ln in nonempty) if nonempty else 0

    blocks: list[Block] = []
    cur: list[str] = []

    def flush() -> None:
        if cur:
            text = _join_lines(cur)
            if text:
                blocks.append({"type": "para", "text": text})
            cur.clear()

    def add_heading(text: str) -> None:
        text = clean_inline(_MD_HEADING.sub("", text))
        if text:
            blocks.append({"type": "heading", "text": text})

    if mode == "blank":
        groups: list[list[str]] = [[]]
        for ln in lines:
            if ln.strip():
                groups[-1].append(ln)
            elif groups[-1]:
                groups.append([])
        for g in groups:
            if not g:
                continue
            if len(g) == 1 and looks_like_heading(g[0]):
                add_heading(g[0])
            elif _MD_HEADING.match(g[0].strip()):
                add_heading(g[0])
                if g[1:]:
                    cur.extend(g[1:])
                    flush()
            else:
                cur.extend(g)
                flush()
        return blocks

    if mode == "line":
        for s in nonempty:
            if looks_like_heading(s):
                add_heading(s)
            else:
                cur.append(s)
                flush()
        return blocks

    # heuristic mode
    for i, raw in enumerate(lines):
        s = raw.strip()
        if not s:
            flush()
            continue
        nxt = next((ln.strip() for ln in lines[i + 1:] if ln.strip()), "")
        prev_ended = not cur or ends_sentence(cur[-1]) or len(cur[-1]) < 0.6 * median_len
        next_ok = not nxt or nxt[:1].isupper() or nxt[:1].isdigit() or _BULLET.match(nxt)
        bullet_like = _BULLET.match(s) and not _NUMBER_PREFIX.match(s)
        if prev_ended and next_ok and not bullet_like and looks_like_heading(s):
            flush()
            add_heading(s)
            continue
        if _BULLET.match(s):
            flush()
        elif cur:
            prev = cur[-1]
            if ends_sentence(prev) and median_len > 40 and len(prev) < 0.75 * median_len:
                flush()
        cur.append(s)
    flush()
    return blocks


# --------------------------------------------------------------------------
# Format-specific extraction
# --------------------------------------------------------------------------

def strip_headers_footers(pages: list[list[str]]) -> list[list[str]]:
    """Remove page numbers and lines repeated at the top/bottom of many pages."""
    n = len(pages)

    def norm(s: str) -> str:
        return re.sub(r"\d+", "#", s.strip().lower())

    repeated: set[str] = set()
    if n >= 2:
        counts: Counter[str] = Counter()
        for lines in pages:
            ne = [ln for ln in lines if ln.strip()]
            counts.update({norm(ln) for ln in ne[:3] + ne[-3:]})
        threshold = 2 if n == 2 else max(2, math.ceil(0.4 * n))
        repeated = {k for k, c in counts.items() if c >= threshold and len(k) <= 150}

    result = []
    for lines in pages:
        idx = [i for i, ln in enumerate(lines) if ln.strip()]
        edge = set(idx[:3] + idx[-3:])
        num_edge = set(idx[:2] + idx[-2:])
        kept = []
        for i, ln in enumerate(lines):
            if i in edge and norm(ln) in repeated:
                continue
            if i in num_edge and is_page_number(ln):
                continue
            kept.append(ln)
        result.append(kept)
    return result


def extract_pdf(data: bytes) -> list[Block]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                raise ExtractionError("This PDF is password-protected. Remove the password and try again.")
        pages = []
        for page in reader.pages:
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            pages.append(text.splitlines())
    except ExtractionError:
        raise
    except (PdfReadError, Exception) as e:  # noqa: BLE001 - any parser failure
        raise ExtractionError(f"Couldn't read this PDF. It may be damaged. ({type(e).__name__})")

    total_chars = sum(len("".join(p).strip()) for p in pages)
    if not pages or total_chars < max(50, 15 * len(pages)):
        raise ExtractionError(
            "This PDF has no selectable text. It looks like a scanned document (images of pages). "
            "Run it through an OCR tool first (for example, open it in Google Drive with Google Docs, "
            "or use 'Recognize text' in your PDF app), then upload the result."
        )
    pages = strip_headers_footers(pages)
    lines = [ln for p in pages for ln in p]
    return lines_to_blocks(lines, "heuristic")


def extract_docx(data: bytes) -> list[Block]:
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        document = docx.Document(io.BytesIO(data))
    except Exception as e:  # noqa: BLE001
        raise ExtractionError(f"Couldn't open this Word file. Make sure it's a .docx (not an old .doc). ({type(e).__name__})")

    blocks: list[Block] = []
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, document)
            text = clean_inline(p.text)
            if not text:
                continue
            style = (p.style.name if p.style is not None else "") or ""
            runs = [r for r in p.runs if r.text.strip()]
            all_bold = bool(runs) and all(r.bold for r in runs)
            is_heading = style.lower().startswith(("heading", "title", "subtitle")) or (
                all_bold and len(text) <= 100 and text[-1] not in ".,;!?"
            )
            blocks.append({"type": "heading" if is_heading else "para", "text": text})
        elif tag == "tbl":
            table = Table(child, document)
            for row in table.rows:
                cells = []
                for cell in row.cells:
                    t = clean_inline(cell.text)
                    if t and (not cells or cells[-1] != t):  # merged cells repeat
                        cells.append(t)
                if cells:
                    line = ", ".join(cells)
                    blocks.append({"type": "para", "text": line if ends_sentence(line) else line + "."})
    return blocks


def extract_txt(data: bytes) -> list[Block]:
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            if enc == "utf-16" and not data[:2] in (b"\xff\xfe", b"\xfe\xff"):
                continue
            break
        except UnicodeDecodeError:
            continue
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    nonempty = [ln for ln in lines if ln.strip()]
    if not nonempty:
        return []
    first = next(i for i, ln in enumerate(lines) if ln.strip())
    last = max(i for i, ln in enumerate(lines) if ln.strip())
    has_blank = any(not ln.strip() for ln in lines[first:last])
    median_len = statistics.median(len(ln) for ln in nonempty)
    if has_blank:
        mode = "blank"
    elif median_len > 120:
        mode = "line"  # one paragraph per (unwrapped) line
    else:
        mode = "heuristic"
    return lines_to_blocks(lines, mode)


def extract(filename: str, data: bytes) -> list[Block]:
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "pdf" or data[:5] == b"%PDF-":
        blocks = extract_pdf(data)
    elif ext == "docx":
        blocks = extract_docx(data)
    elif ext == "txt":
        blocks = extract_txt(data)
    elif ext == "doc":
        raise ExtractionError("Old .doc files aren't supported. Open it in Word and 'Save as' .docx, then try again.")
    else:
        raise ExtractionError("Unsupported file type. Please upload a PDF, DOCX or TXT file.")
    blocks = [b for b in blocks if b["text"].strip()]
    if not any(b["type"] == "para" for b in blocks):
        if blocks:  # only "headings" - treat them as paragraphs
            blocks = [{"type": "para", "text": b["text"]} for b in blocks]
        else:
            raise ExtractionError("No readable text was found in this file.")
    return blocks


# --------------------------------------------------------------------------
# Sentence splitting and chunking
# --------------------------------------------------------------------------

_ABBREV = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e",
    "inc", "ltd", "co", "corp", "no", "fig", "approx", "dept", "est", "u.s",
    "u.k", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept",
    "oct", "nov", "dec", "mt", "rs", "avg", "min", "max", "al",
}
_SENT_SPLIT = re.compile(r"(?<=[.!?])[\"'”’)\]]*\s+(?=[\"'“‘(\[]?[A-Z0-9])")


def split_sentences(text: str) -> list[str]:
    parts = []
    pos = 0
    for m in _SENT_SPLIT.finditer(text):
        parts.append(text[pos:m.start()] + text[m.start():m.end()].rstrip())
        pos = m.end()
    parts.append(text[pos:])
    # re-merge splits that happened after abbreviations or initials ("J. Smith")
    merged: list[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if merged:
            last_word = merged[-1].rstrip("\"'”’)]").split()[-1].lower().rstrip(".")
            if last_word in _ABBREV or (len(last_word) == 1 and last_word.isalpha()):
                merged[-1] = merged[-1] + " " + p
                continue
        merged.append(p)
    return merged


def chunk_blocks(blocks: list[Block], min_len: int = CHUNK_MIN, max_len: int = CHUNK_MAX) -> list[dict]:
    """Pack blocks into chunks of ~min_len..max_len characters.

    Each chunk: {"heading": str | None, "paras": [str, ...]}.
    A heading always starts a new chunk. Sentences are never split.
    A paragraph is kept whole when the chunk already has enough text.
    """
    chunks: list[dict] = []
    cur: dict = {"heading": None, "paras": []}
    cur_len = 0
    open_para = False  # True when the last para in cur can take more sentences

    def push() -> None:
        nonlocal cur, cur_len, open_para
        if cur["heading"] or cur["paras"]:
            chunks.append(cur)
        cur = {"heading": None, "paras": []}
        cur_len = 0
        open_para = False

    for b in blocks:
        if b["type"] == "heading":
            if cur["heading"] and not cur["paras"] and cur_len + len(b["text"]) < 300:
                cur["heading"] += "\n" + b["text"]  # stacked headings (title + section)
            else:
                push()
                cur["heading"] = b["text"]
            cur_len = len(cur["heading"])
            continue
        text = b["text"]
        if cur_len >= min_len and cur_len + len(text) > max_len:
            push()
        if cur_len + len(text) <= max_len:
            cur["paras"].append(text)
            cur_len += len(text) + 1
            continue
        # paragraph has to be split across chunks at sentence boundaries
        open_para = False
        for sent in split_sentences(text):
            if cur_len > 0 and cur_len + len(sent) > max_len and (cur["paras"] or cur_len >= min_len):
                push()
            if open_para:
                cur["paras"][-1] += " " + sent
            else:
                cur["paras"].append(sent)
                open_para = True
            cur_len += len(sent) + 1
        open_para = False
    push()

    # fold a tiny trailing chunk into the previous one
    if len(chunks) >= 2:
        last, prev = chunks[-1], chunks[-2]
        last_len = sum(len(p) for p in last["paras"])
        prev_len = sum(len(p) for p in prev["paras"]) + len(prev["heading"] or "")
        if not last["heading"] and last_len < 200 and prev_len + last_len <= max_len * 1.25:
            prev["paras"].extend(last["paras"])
            chunks.pop()
    return chunks


def chunk_text_length(chunk: dict) -> int:
    return len(chunk.get("heading") or "") + sum(len(p) for p in chunk["paras"])
