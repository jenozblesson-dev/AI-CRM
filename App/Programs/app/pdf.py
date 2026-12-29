"""Writes words into a PDF, with the letters that every PDF reader has (Helvetica). pypdf puts the parts together."""
import io

from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

WIDE, HIGH, EDGE, SIZE, LINE = 595, 842, 50, 11, 16  # A4 in points
SIZES = {"title": 16, "heading": 13, "text": SIZE}


def _width(text, size):
    """A little more than the real width, so that no line runs over the edge."""
    return sum(0.95 if letter in "mwMW@%" else 0.76 if letter.isupper() else 0.3 if letter in " .,:;'il|" else 0.6 for letter in text) * size


def _lines(text, size):
    """The text in lines that fit on the page. A word that is too long is cut."""
    for whole in str(text).splitlines() or [""]:
        line = ""
        for word in whole.split(" "):
            while _width(word, size) > WIDE - 2 * EDGE:
                cut = next(n for n in range(len(word), 0, -1) if _width(word[:n], size) <= WIDE - 2 * EDGE)
                yield from ([line] if line else [])
                yield word[:cut]
                line, word = "", word[cut:]
            if line and _width(f"{line} {word}", size) > WIDE - 2 * EDGE:
                yield line
                line = word
            else:
                line = f"{line} {word}" if line else word
        yield line


class Pdf:
    def __init__(self, title):
        self.writer, self.page, self.foot = PdfWriter(), [], title
        self.writer.add_metadata({"/Title": title})
        self.high = 0

    def add(self, text, kind="text"):
        size, lines = SIZES[kind], list(_lines(text, SIZES[kind]))
        space = 0 if kind == "text" else LINE
        if self.high < EDGE + space + size * 1.4 * (len(lines) if kind == "text" and len(lines) < 5 else 1) + (0 if kind == "text" else 3 * LINE):
            self._close()
        self.high -= space
        for line in lines:
            if self.high < EDGE + LINE:
                self._close()
            self.high -= size * 1.4
            self.page.append((EDGE, self.high, size, line, kind != "text"))

    def _close(self):
        """Writes the page that is full, and starts the next one."""
        if self.page:
            page = self.writer.add_blank_page(WIDE, HIGH)
            words = [*self.page, (EDGE, EDGE / 2, 8, f"{self.foot}. Page {len(self.writer.pages)}", False)]
            stream = DecodedStreamObject()
            stream.set_data(b"BT\n" + b"".join(b"/%s %d Tf 1 0 0 1 %d %.1f Tm (%s) Tj\n" % (b"F2" if bold else b"F1", size, x, y, _letters(text)) for x, y, size, text, bold in words) + b"ET")
            page[NameObject("/Contents")] = self.writer._add_object(stream.flate_encode())
            page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject(f"/F{n}"): DictionaryObject({
                NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject(name), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
                for n, name in ((1, "/Helvetica"), (2, "/Helvetica-Bold"))})})
        self.page, self.high = [], HIGH - EDGE

    def add_file(self, data, kind):
        """The pages of a PDF, or a picture on a page of its own."""
        self._close()
        if kind != ".pdf":
            kept = io.BytesIO()
            Image.open(io.BytesIO(data)).convert("RGB").save(kept, "PDF", resolution=150)
            data = kept.getvalue()
        for page in PdfReader(io.BytesIO(data)).pages:
            self.writer.add_page(page)

    def file(self):
        self._close()
        kept = io.BytesIO()
        self.writer.write(kept)
        return kept.getvalue()


def _letters(text):
    data = text.encode("cp1252", "replace")
    return data.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
