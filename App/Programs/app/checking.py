"""The fixed check of an answer: every name, date and number in it must be in the rows that were found."""
import re

MONTHS = "january february march april may june july august september october november december".split()
MONTH = "|".join(MONTHS)
DATES = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? ({MONTH})\b,?(?: (\d{{4}}))?|\b({MONTH}) (\d{{1,2}})(?:st|nd|rd|th)?\b(?!\d),?(?: (\d{{4}}))?|\b({MONTH}) (\d{{4}})|\b(\d{{4}})-(\d\d)-(\d\d)\b")
DAYS_OF_ONE_MONTH = re.compile(rf"\b((?:\d{{1,2}}(?:st|nd|rd|th)?(?:, and |, | and ))+\d{{1,2}}(?:st|nd|rd|th)?) ((?:{MONTH})\b(?: \d{{4}})?)")
CODES = re.compile(r"\b[a-z]{1,3}\d+(?:-\d+)?\b|\b\d{1,2}:\d\d\b")  # such as FW1026-3, H056 and 11:20
NUMBERS = re.compile(r"\d[\d,]*(?:\.\d+)?")
IN_WORDS = {word: n for n, word in enumerate("two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 2)}
NO_NAMES = {*MONTHS, "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "i", "fernhaven", "wealth", "crm", "pounds"}


def _take_out(pattern, text):
    return pattern.findall(text), pattern.sub(" ", text)


def _each_day(found):
    """ "2, 4 and 9 December 2026" becomes three whole dates."""
    return ", ".join(f"{one} {found[2]}" for one in re.findall(r"\d+", found[1]))


def _facts(text):
    """The dates, codes and numbers in a text. A number inside a date or a code does not count as a number."""
    found, text = _take_out(DATES, DAYS_OF_ONE_MONTH.sub(_each_day, text.lower()))
    dates = set()
    for d1, m1, y1, m2, d2, y2, m3, y3, y4, m4, d4 in found:
        month = MONTHS.index(m1 or m2 or m3) + 1 if m1 or m2 or m3 else int(m4)
        dates.add((int(y1 or y2 or y3 or y4 or 0), month, int(d1 or d2 or d4 or 0)))
    codes, text = _take_out(CODES, text)
    numbers = {float(number.replace(",", "")) for number in NUMBERS.findall(text)}
    numbers |= {float(IN_WORDS[word]) for word in re.findall(r"[a-z]+", text) if word in IN_WORDS}
    return dates, set(codes), numbers


def numbers_in(text):
    """The numbers in a text, without those in a date or a code such as FW1001."""
    return _facts(text)[2]


def _same_day(said, dates):
    """A date without its year, or a month without its day, fits every date with the same rest."""
    return any(all(not s or s == d for s, d in zip(said, date)) for date in dates)


def words_of(text):
    return {re.sub(r"['’]s?$", "", word) for word in re.findall(r"[^\W\d_][\w'’-]*", text.lower())}


def _wrong_name(answer, allowed, names):
    for found in re.finditer(r"[^\W\d_][\w'’-]*", answer):
        word = found.group()
        plain = re.sub(r"['’]s?$", "", word.lower())
        if not word[0].isupper() or plain in allowed or plain in NO_NAMES:
            continue
        starts_a_sentence = not (before := answer[:found.start()].rstrip(" \"'(*-\n")) or before[-1] in ".!?:"
        if not starts_a_sentence or plain in names:
            return True
    return False


def fits(answer, rows, number, names):
    """rows is the text of everything that was found. number is what the code worked out, or nothing. names are the words of all names in the record."""
    if not answer.strip():
        return False
    dates, codes, numbers = _facts(answer)
    right_dates, right_codes, right_numbers = _facts(rows)
    if number is not None:
        accepted = {float(number), float(round(number))}
        if not numbers & accepted:
            return False
        right_numbers |= accepted
    years = {float(date[0]) for date in right_dates}
    return (all(_same_day(date, right_dates) for date in dates) and codes <= right_codes and numbers <= right_numbers | years
            and not _wrong_name(answer, words_of(rows), names))
