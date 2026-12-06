"""Generate sample documents for testing ListenUp.

Needs reportlab (pip install reportlab) for the PDFs; python-docx for the DOCX.
Writes into tests/samples/.
"""

from pathlib import Path

OUT = Path(__file__).resolve().parent / "samples"
OUT.mkdir(exist_ok=True)

PARAS = [
    ("heading", "1. Introduction"),
    ("para", "Northwind Coffee began as a single roastery in Pune in 2014. By 2022 it operated forty-two cafes "
             "across five cities and sold packaged beans through three national grocery chains. Revenue grew at "
             "an average of 28 percent a year, but margins fell sharply as the company expanded."),
    ("para", "The founders, Priya Rao and Daniel Mehta, faced a difficult question. Should they keep opening new "
             "cafes, or should they slow down and fix the operations they already had? This case study follows "
             "their decision over twelve months."),
    ("heading", "2. The Market Situation"),
    ("para", "India's specialty coffee market was growing quickly. Young professionals in large cities were willing "
             "to pay a premium for single-origin beans and well-made espresso drinks. At the same time, competition "
             "was intense: international chains, local startups and quick-commerce delivery apps all fought for the "
             "same customers. Rents in prime locations rose by almost 15 percent in two years."),
    ("para", "Dr. Anita Shah, an industry analyst, described the market as \"crowded but far from saturated.\" She "
             "argued that the winners would be companies with strong supply chains and consistent quality, not "
             "simply the ones with the most outlets. Many investors agreed, e.g. by favouring firms with healthy "
             "unit economics over raw growth."),
    ("heading", "3. Operational Challenges"),
    ("para", "Northwind's rapid growth had created problems. Each new cafe took longer to reach break-even than the "
             "last. Staff turnover was above 40 percent, and training was inconsistent between cities. Customers "
             "noticed: online ratings slipped from 4.6 to 4.1 stars in eighteen months. Inventory was managed with "
             "spreadsheets, and waste of milk and baked goods reached nearly 9 percent of food cost."),
    ("para", "The roastery itself was running at 92 percent of capacity. Any further expansion would require a new "
             "facility, costing an estimated 18 crore rupees. The finance team warned that the company could not "
             "fund both a new roastery and its planned twenty new cafes without raising outside capital."),
    ("heading", "4. The Decision"),
    ("para", "After weeks of debate, the founders chose a middle path. They paused new cafe openings for nine months, "
             "invested in a simple point-of-sale and inventory system, and created a central training academy. They "
             "also closed four of the weakest cafes. The decision was unpopular with some investors, who wanted "
             "faster growth."),
    ("para", "Within a year, waste fell to 4 percent, staff turnover dropped to 25 percent, and ratings recovered to "
             "4.5 stars. Same-store sales grew by 11 percent. With healthier numbers, Northwind raised new funding on "
             "better terms and resumed expansion, this time at a pace its systems could support."),
    ("heading", "Discussion Questions"),
    ("para", "Was pausing expansion the right decision, or did Northwind risk losing ground to competitors? What "
             "metrics should the founders track to decide when to grow again? How would you balance investor "
             "pressure against operational reality?"),
]


def make_txt() -> Path:
    lines = ["Northwind Coffee: Growth or Focus?", ""]
    for kind, text in PARAS:
        if kind == "heading":
            lines += [text, ""]
        else:
            # hard-wrap at ~70 chars with a hyphenated break, like text copied from a PDF
            words, cur = text.split(), ""
            for w in words:
                if len(cur) + len(w) + 1 > 70:
                    lines.append(cur)
                    cur = w
                else:
                    cur = (cur + " " + w).strip()
            lines += [cur, ""]
    p = OUT / "sample_case_study.txt"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def make_pdf() -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    p = OUT / "sample_case_study.pdf"
    c = canvas.Canvas(str(p), pagesize=A4)
    width, height = A4
    left, right = 72, width - 72
    font, size, leading = "Helvetica", 11, 15
    max_w = right - left
    page = 1

    def header_footer():
        c.setFont("Helvetica-Oblique", 9)
        c.drawString(left, height - 40, "Northwind Coffee Case Study - Confidential")
        c.drawCentredString(width / 2, 30, str(page))
        c.drawRightString(right, 30, "Harbor Business School")

    def new_page():
        nonlocal y, page
        c.showPage()
        page += 1
        header_footer()
        y = height - 80

    header_footer()
    y = height - 80
    c.setFont("Helvetica-Bold", 16)
    c.drawString(left, y, "Northwind Coffee: Growth or Focus?")
    y -= 30
    for kind, text in PARAS * 2:  # repeat content so the PDF spans several pages
        if kind == "heading":
            if y < 140:
                new_page()
            y -= 8
            c.setFont("Helvetica-Bold", 13)
            c.drawString(left, y, text)
            y -= leading + 4
            continue
        c.setFont(font, size)
        words, line = text.split(), ""
        lines = []
        for w in words:
            trial = (line + " " + w).strip()
            if c.stringWidth(trial, font, size) <= max_w:
                line = trial
            else:
                # hyphenate long words at the line end, the way typeset PDFs do
                if len(w) >= 9 and "-" not in w:
                    cut = len(w) // 2
                    head = (line + " " + w[:cut] + "-").strip()
                    if c.stringWidth(head, font, size) <= max_w:
                        lines.append(head)
                        line = w[cut:]
                        continue
                lines.append(line)
                line = w
        lines.append(line)
        for ln in lines:
            if y < 70:
                new_page()
                c.setFont(font, size)
            c.drawString(left, y, ln)
            y -= leading
        y -= 8
    c.save()
    return p


def make_scanned_pdf() -> Path:
    """A PDF with only a drawn image and no text layer (like a scan)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    p = OUT / "scanned.pdf"
    c = canvas.Canvas(str(p), pagesize=A4)
    for _ in range(2):
        for i in range(30):
            c.rect(72, 760 - i * 22, 300 + (i * 37) % 150, 10, fill=1, stroke=0)
        c.showPage()
    c.save()
    return p


def make_docx() -> Path:
    import docx

    d = docx.Document()
    d.add_heading("Northwind Coffee: Growth or Focus?", 0)
    for kind, text in PARAS:
        if kind == "heading":
            d.add_heading(text, 1)
        else:
            d.add_paragraph(text)
    t = d.add_table(rows=3, cols=2)
    for r, (a, b) in enumerate([("Metric", "Value"), ("Waste", "4 percent"), ("Turnover", "25 percent")]):
        t.cell(r, 0).text, t.cell(r, 1).text = a, b
    p = OUT / "sample_case_study.docx"
    d.save(str(p))
    return p


if __name__ == "__main__":
    for f in (make_txt(), make_pdf(), make_scanned_pdf(), make_docx()):
        print("wrote", f)
