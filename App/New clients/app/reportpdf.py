"""The test report as a PDF."""
import io
from html import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from app import report
from app.pages import MADE_UP

EDGE = 36  # points
BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=9.5, leading=13, spaceAfter=6)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7.5, leading=9.5, spaceAfter=0, splitLongWords=1)
TITLE = ParagraphStyle("title", parent=BODY, fontName="Helvetica-Bold", fontSize=16, leading=20, spaceAfter=8)
HEADING = ParagraphStyle("heading", parent=TITLE, fontSize=12, leading=16, spaceBefore=12, spaceAfter=5, keepWithNext=1)
SHARES = {"Each application and reply": (5, 15, 32, 27, 6, 15, 6), "For a person to read": (5, 27, 25, 27, 16), "The fixed checks": (5, 36, 36, 14, 9), "Not tested yet": (13, 30, 11, 18, 28)}


def pdf(run, running=False):
    kept, wide = io.BytesIO(), landscape(A4)[0] - 2 * EDGE
    paper = SimpleDocTemplate(kept, pagesize=landscape(A4), leftMargin=EDGE, rightMargin=EDGE, topMargin=EDGE, bottomMargin=EDGE, title="Test report, New clients", author="Fernhaven Wealth, a made-up company", lang="en")
    story = [Paragraph("Test report: New clients (onboarding with KYC)", TITLE)]
    for kind, *more in report.parts(run, running):
        if kind == report.WORDS:
            story.append(Paragraph(_safe(more[0]), BODY))
        elif kind == report.HEADING:
            story.append(Paragraph(_safe(more[0]), HEADING))
        elif kind == report.FACTS:
            story += [_table([[Paragraph(f"<b>{_safe(name)}</b>", SMALL), _cell(value)] for name, value in more[0]], [wide * 0.32, wide * 0.68]), Spacer(1, 8)]
        else:
            heading, rows, label = more
            shares = SHARES[label]
            story += [_table([[Paragraph(f"<b>{_safe(one)}</b>", SMALL) for one in heading], *([_cell(cell) for cell in row] for row in rows)], [wide * share / sum(shares) for share in shares], headings=1), Spacer(1, 8)]
    paper.build(story, onFirstPage=_foot, onLaterPages=_foot)
    return kept.getvalue()


def _table(rows, widths, headings=0):
    look = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#c4cdd1")), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    if headings:
        look.append(("LINEBELOW", (0, 0), (-1, 0), 1.2, colors.black))
    return LongTable(rows, colWidths=widths, repeatRows=headings, splitInRow=1, hAlign="LEFT", style=TableStyle(look))


def _cell(cell):
    if isinstance(cell, report.Strong):
        return Paragraph(f"<b>{_safe(cell.words)}</b>", SMALL)
    return Paragraph(_safe(cell.words if isinstance(cell, report.Fold) else cell), SMALL)


def _safe(words):
    return escape(words).replace("\n", "<br/>")


def _foot(canvas, paper):
    canvas.setFont("Helvetica", 7.5)
    canvas.drawString(EDGE, 18, MADE_UP)
    canvas.drawRightString(landscape(A4)[0] - EDGE, 18, f"Page {paper.page}")
