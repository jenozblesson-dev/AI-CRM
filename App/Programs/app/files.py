"""Opens a file that a person adds: a PDF, a JPG or PNG picture, or a saved email. Each page has its text, its picture, or both."""
import email
import email.policy
import email.utils
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app import form_layout, parts, picture, places, second_reader
from app.rules import value
from app.texts import say

PICTURES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
KINDS = PICTURES | {".pdf": "application/pdf", ".eml": "message/rfc822"}


class NotReadable(Exception):
    """The words say why, and are shown to the person."""


@dataclass
class Page:
    texts: list = field(default_factory=list)  # the real text of the file, or what the second reading tool read, twice
    photo: bytes = None  # the picture for the AI model, upright. Nothing when the file has real text
    places: list = field(default_factory=list)  # of an application form: each place, and whether it is empty
    clean: object = None  # of a scan: the page in black and white, to cut out parts for a second look
    pieces: list = field(default_factory=list)  # of a scan: where the second reading tool found words
    number: int = 0  # its place in the file
    is_form: bool = False  # a page of our application form. Then the place of a detail comes from its printed label
    layout: object = None  # of a scan of our application form: where the empty form has its boxes (form_layout.py)
    by_hand: bool = False  # filled in or written with a pen. Then a person always checks it
    closer: dict = field(default_factory=dict)  # of a scan: what the second reading tool read on one part of it, larger

    @property
    def text(self):
        return self.texts[0] if self.texts else ""


def largest():
    """The largest file, in bytes."""
    return value("largest_file_mb") * 1024 * 1024


def kind_of(name):
    return Path(name).suffix.lower()


def check(name, data):
    """Quick checks before the file is kept: its size, its kind, a password and the number of pages."""
    if len(data) > largest():
        raise NotReadable(say("file_too_large"))
    kind = kind_of(name)
    if kind not in KINDS:
        raise NotReadable(say("wrong_kind_of_file"))
    if not data:
        raise NotReadable(say("nothing_read"))
    if kind == ".pdf":
        _pages_of(data)
    elif kind != ".eml":
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
        except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as error:
            raise NotReadable(say("nothing_read")) from error


def open_file(name, data):
    """The pages of the file, with the text of each one. For a scan or photo, the second reading tool reads it here."""
    check(name, data)
    kind = kind_of(name)
    if kind == ".eml":
        return [Page([_email(data)])]
    pages = _pdf(data) if kind == ".pdf" else [_picture(data)]
    for number, page in enumerate(pages):
        page.number = number
    return pages


def part(name, data, spot):
    """One place of a scan, cut out and larger, for the person who compares the two readings. spot: [number of the page, left, top, right, foot]. The page is straightened as it was for the reading."""
    def only_straight(image):
        return Page(clean=picture.straighten(image)[1])
    pages = _pdf(data, only_straight) if kind_of(name) == ".pdf" else [_picture(data, only_straight)]
    return parts.picture(pages[spot[0]], spot[1:])


def own_words(name, data):
    """The subject and the words of a saved email, without the sender and the date."""
    return _email(data).split("\nDate: ", 1)[1].partition("\n")[2]


def _email(data):
    message = email.message_from_bytes(data, policy=email.policy.default)
    body = message.get_body(("plain", "html"))
    text = body.get_content() if body else ""
    if body and body.get_content_subtype() == "html":
        text = re.sub(r"<(style|script).*?</\1>|<[^>]+>", " ", text, flags=re.S | re.I)
    if not text.strip():
        raise NotReadable(say("nothing_read"))
    return f"From: {message.get('From', '')}\nDate: {message.get('Date', '')}\nSubject: {message.get('Subject', '')}\n\n{text}"


def attachments(data):
    """[(name, content)] of the files in an email. An email inside an email is left out."""
    found = []
    for part in email.message_from_bytes(data, policy=email.policy.default).iter_attachments():
        content = part.get_payload(decode=True)
        if content and part.get_filename() and part.get_content_disposition() != "inline":
            found.append((part.get_filename(), content))
    return found


def sender(name, data):
    """The email address that a saved email came from. Nothing for a paper."""
    if kind_of(name) != ".eml":
        return None
    message = email.message_from_bytes(data, policy=email.policy.default)
    return email.utils.parseaddr(str(message.get("From", "")))[1] or "unknown"


def _pages_of(data):
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise NotReadable(say("file_password"))
        if len(reader.pages) > value("most_pages"):
            raise NotReadable(say("too_many_pages"))
        return list(reader.pages)
    except (PyPdfError, ValueError, KeyError, OSError) as error:
        raise NotReadable(say("nothing_read")) from error


def _pdf(data, prepare=None):
    pages = []
    try:
        for page in _pages_of(data):
            text = page.extract_text() or ""
            if len(re.sub(r"\W", "", text)) >= 20:
                pages.append(Page([text], places=places.in_text(text)))
            elif found := list(page.images):  # a scanned page is one large picture
                largest = max((one.image for one in found), key=lambda image: image.width * image.height)
                pages.append((prepare or _prepared)(largest))
    except (PyPdfError, ValueError, KeyError, OSError) as error:
        raise NotReadable(say("nothing_read")) from error
    if not pages:
        raise NotReadable(say("nothing_read"))
    return pages


def _picture(data, prepare=None):
    try:
        with Image.open(io.BytesIO(data)) as image:
            return (prepare or _prepared)(image)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise NotReadable(say("nothing_read")) from error


def _prepared(image):
    upright, clean = picture.straighten(image)
    texts, pieces, more = second_reader.read(clean)
    layout = form_layout.on(pieces)
    return Page(texts, picture.for_the_model(upright), places.on_picture(clean, pieces, more, layout), clean, pieces, layout=layout)
