"""A letter as a PDF for the practice outbox."""
import io

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

from app.pages import day

NORMAL, LARGE = 11, 18  # size of the letters, in points
FONT, BOLD = "Helvetica", "Helvetica-Bold"
EDGE = 60


def pdf(address, today, words, large=False):
    size, kept = LARGE if large else NORMAL, io.BytesIO()
    page = canvas.Canvas(kept, pagesize=A4, invariant=1)
    page.setTitle(words.split("\n")[0])
    wide, tall = A4
    height = tall - EDGE
    title, *lines = words.split("\n")
    for text, font in [("Fernhaven Wealth", BOLD), ("", FONT), *((part.strip(), FONT) for part in (address or "").split(",")), ("", FONT), (day(today), FONT), ("", FONT), (title, BOLD), *((line, FONT) for line in lines)]:
        for piece in simpleSplit(text, font, size, wide - 2 * EDGE) or [""]:
            if height < EDGE:
                page.showPage()
                height = tall - EDGE
            page.setFont(font, size)
            page.drawString(EDGE, height, piece)
            height -= size * 1.5
    page.save()
    return kept.getvalue()
