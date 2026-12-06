"""Offline tests for extraction, cleaning and chunking. Run: python tests/test_textproc.py"""

import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import textproc  # noqa: E402

SAMPLES = Path(__file__).resolve().parent / "samples"


def test_pdf_cleaning():
    blocks = textproc.extract("s.pdf", (SAMPLES / "sample_case_study.pdf").read_bytes())
    text = " ".join(b["text"] for b in blocks)
    assert "Confidential" not in text, "repeated header not removed"
    assert "Harbor Business School" not in text, "repeated footer not removed"
    assert not re.search(r"\b\w+- \w", text.replace("forty-two", "")), "hyphenation at line end not fixed"
    assert "competitors" in text and "break-even" in text
    heads = [b["text"] for b in blocks if b["type"] == "heading"]
    assert "1. Introduction" in heads and "Discussion Questions" in heads, heads
    # wrapped lines joined into full paragraphs
    assert any(b["text"].startswith("Northwind Coffee began") and b["text"].endswith("expanded.") for b in blocks)


def test_scanned_pdf():
    try:
        textproc.extract("scan.pdf", (SAMPLES / "scanned.pdf").read_bytes())
    except textproc.ExtractionError as e:
        assert "scanned" in str(e)
    else:
        raise AssertionError("scanned PDF not detected")


def test_formats_agree():
    def summary(name):
        chunks = textproc.chunk_blocks(textproc.extract(name, (SAMPLES / name).read_bytes()))
        return [(c["heading"], c["paras"][:2]) for c in chunks[:4]]
    assert summary("sample_case_study.txt") == summary("sample_case_study.docx")
    assert summary("sample_case_study.txt") == summary("sample_case_study.pdf")


def test_page_numbers():
    pages = [["Page 1 of 3", "Real text here."], ["Some text.", "- 2 -"], ["Body.", "iii"]]
    out = textproc.strip_headers_footers(pages)
    assert out == [["Real text here."], ["Some text."], ["Body."]], out


def test_txt_unwrapped_lines():
    data = ("A very long paragraph. " * 10 + "\n" + "Another long paragraph here. " * 10 + "\n").encode()
    blocks = textproc.extract("x.txt", data)
    assert len(blocks) == 2 and all(b["type"] == "para" for b in blocks)


def test_sentences():
    s = textproc.split_sentences('Dr. Smith met Mr. J. Doe at 5 p.m. today. Sales rose 4.5% (e.g. in Q3). "Great!" she said. Next one?')
    assert s == ["Dr. Smith met Mr. J. Doe at 5 p.m. today.", "Sales rose 4.5% (e.g. in Q3).", '"Great!" she said.', "Next one?"], s


def test_chunk_sizes_and_sentences():
    rnd = random.Random(1)
    words = "market growth strategy customer revenue margin team decision analysis supply".split()
    paras = []
    for _ in range(60):
        sents = []
        for _ in range(rnd.randint(1, 12)):
            sents.append(" ".join(rnd.choice(words) for _ in range(rnd.randint(5, 30))).capitalize() + ".")
        paras.append(" ".join(sents))
    blocks = [{"type": "para", "text": p} for p in paras]
    blocks.insert(20, {"type": "heading", "text": "Middle Heading"})
    chunks = textproc.chunk_blocks(blocks)
    lens = [textproc.chunk_text_length(c) for c in chunks]
    # never cut mid-sentence: every paragraph piece ends with a full stop
    for c in chunks:
        for p in c["paras"]:
            assert p.endswith("."), p[-40:]
    # all sentences preserved in order
    joined = " ".join(" ".join(c["paras"]) for c in chunks)
    assert joined.split() == " ".join(paras).split()
    assert all(length <= 1250 for length in lens), lens
    inner = [ln for c, ln in zip(chunks, lens) if c is not chunks[-1] and chunks[chunks.index(c) + 1]["heading"] is None]
    assert sum(1 for ln in inner if ln < 800) <= 1, lens
    assert any(c["heading"] == "Middle Heading" for c in chunks)
    print("  chunk sizes:", lens)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
