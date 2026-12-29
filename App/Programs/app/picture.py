"""Turns a scan or photo the right way up, straightens it and takes out shadows, so that both readers can read it well."""
import io

from PIL import Image, ImageChops, ImageFilter, ImageOps

from app import second_reader

LONGEST_SIDE = 2400  # enough for small print, and still quick
FOR_THE_MODEL = 1600
WHITE, STRAIGHT = 255, 0.25  # degrees
MANY = 60  # letters in clear words, enough to know that a page lies the right way


def flat(picture):
    """Black letters on white, without shadow: each spot is compared with the paper around it."""
    grey = picture.convert("L")
    small = grey.resize((max(1, grey.width // 8), max(1, grey.height // 8)), Image.Resampling.BILINEAR)
    paper = small.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(6)).resize(grey.size, Image.Resampling.BILINEAR)
    ink = ImageChops.subtract(paper, grey.filter(ImageFilter.GaussianBlur(0.8)))
    # Most of a page is empty paper. What is there is dust and grain, so it becomes white, and the darkest ink becomes black
    # Only the middle of the picture is measured, because a photo can show a dark table around the paper
    middle = ink.crop((ink.width // 5, ink.height // 8, ink.width * 4 // 5, ink.height * 5 // 8))
    grain, darkest = _level(middle, 0.80), max(_level(middle, 0.995), 40)
    low = min(grain * 1.5 + 4, darkest * 0.6)
    return ink.point([round(WHITE - WHITE * min(max((n - low) / (darkest * 0.8 - low), 0), 1)) for n in range(256)])


def _level(picture, share):
    """The brightness below which this share of all dots lies."""
    count, wanted = 0, share * picture.width * picture.height
    for level, dots in enumerate(picture.histogram()):
        count += dots
        if count >= wanted:
            return level
    return WHITE


def _sharpness(small, angle):
    """High when the lines of text lie level: then dark and light rows follow each other."""
    rows = small.rotate(angle, fillcolor=WHITE).resize((1, small.height), Image.Resampling.BOX).tobytes()
    return sum((a - b) ** 2 for a, b in zip(rows, rows[1:]))


def tilt(picture):
    """How many degrees the text is turned, up to 8 to each side. Only the middle is measured, because the edges of the paper are dark lines too."""
    small = picture.crop((picture.width // 7, picture.height // 12, picture.width * 6 // 7, picture.height * 11 // 12))
    small.thumbnail((900, 900))
    best = max(range(-8, 9), key=lambda angle: _sharpness(small, angle))
    return max((best + step * STRAIGHT for step in range(-4, 5)), key=lambda angle: _sharpness(small, angle))


def quarter_turns(picture):
    """How many degrees a page that lies on its side or upside down must be turned."""
    small = picture.copy()
    small.thumbnail((1600, 1600))
    clear = {0: second_reader.clear_letters(small)}
    if clear[0] < MANY:  # most pages lie the right way, and then one look is enough
        clear |= {turn: second_reader.clear_letters(small.rotate(-turn, expand=True)) for turn in (90, 180, 270)}
    return max(clear, key=clear.get)


def cut_out(picture):
    """The paper without the dark table around it."""
    small = picture.convert("L")
    small.thumbnail((300, 300))
    small = small.filter(ImageFilter.MedianFilter(5))
    light = small.point([WHITE if n > _level(small, 0.6) * 0.72 else 0 for n in range(256)])
    # A row or column belongs to the paper when at least half of it is light
    across = [n for n, share in enumerate(light.resize((light.width, 1), Image.Resampling.BOX).tobytes()) if share > WHITE / 2]
    down = [n for n, share in enumerate(light.resize((1, light.height), Image.Resampling.BOX).tobytes()) if share > WHITE / 2]
    if not across or not down:
        return picture
    scale = picture.width / small.width
    box = [round(edge * scale) for edge in (across[0], down[0], across[-1] + 1, down[-1] + 1)]
    return picture.crop(box) if (box[2] - box[0]) * (box[3] - box[1]) > 0.3 * picture.width * picture.height else picture


def straighten(picture):
    """The picture upright and level, once as it is for the AI model, and once clean for the second reader."""
    picture = ImageOps.exif_transpose(picture).convert("RGB")
    if max(picture.size) > LONGEST_SIDE:
        picture.thumbnail((LONGEST_SIDE, LONGEST_SIDE), Image.Resampling.LANCZOS)
    elif max(picture.size) < LONGEST_SIDE * 0.6:
        picture = picture.resize((picture.width * 2, picture.height * 2), Image.Resampling.LANCZOS)
    picture = cut_out(picture)
    turned = quarter_turns(flat(picture))
    if turned:
        picture = picture.rotate(-turned, expand=True)
    angle = tilt(flat(picture))
    if angle:
        picture = picture.rotate(angle, expand=True, fillcolor=(WHITE,) * 3, resample=Image.Resampling.BICUBIC)
    picture = cut_out(picture)
    return picture, flat(picture)


def for_the_model(picture):
    small = picture.copy()
    small.thumbnail((FOR_THE_MODEL, FOR_THE_MODEL), Image.Resampling.LANCZOS)
    data = io.BytesIO()
    small.save(data, "JPEG", quality=90)
    return data.getvalue()
