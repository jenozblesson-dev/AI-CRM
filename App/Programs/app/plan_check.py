"""A second look at the search plan of the AI model, before it is used. Fixed rules put right what a small model often gets wrong.

The rules look only at the words of the question and at the plan. They hold no answer, and work for every question.
"""
import re

from app.rules import FILE
from app.search import NOT_LISTED

NUMBER = r"(\d[\d,]*(?:\.\d+)?)"
MONTHS = "january february march april may june july august september october november december".split()
DATE = rf"(?:the )?(?:(\d{{1,2}})(?:st|nd|rd|th)? )?(?:({'|'.join(MONTHS)}) )?(\d{{4}})\b"
OF_NUMBERS = [  # the words around a number, and the test that they mean
    (rf"(?:at least|no less than|minimum of) (?:£ ?)?{NUMBER}", "at least"), (rf"{NUMBER} ?(?:%|percent|pounds|years|days|seconds)? ?(?:or|and) (?:more|older|over|above|longer|higher)", "at least"),
    (rf"(?:at most|up to|no more than|maximum of) (?:£ ?)?{NUMBER}", "at most"), (rf"{NUMBER} ?(?:%|percent|pounds|years|days|seconds)? ?(?:or|and) (?:less|fewer|younger|under|below|shorter|lower)", "at most"),
    (rf"(?:more than|over|above|older than|longer than|higher than|greater than|larger than) (?:£ ?)?{NUMBER}", "more than"),
    (rf"(?:less than|fewer than|under|below|younger than|shorter than|lower than|smaller than) (?:£ ?)?{NUMBER}", "less than")]
OF_DATES = {"before": "before", "after": "after", "since": "at least"}
SAME_FACT = {"Expired?": "Expiry date", "Age": "Date of birth", "Later than allowed?": "Working days taken"}  # a worked out field, and the field it comes from


def _said(question):
    """What the question says about its numbers and dates: ({number: the tests that its words mean}, [(test, date)])."""
    text, numbers = " ".join(question.lower().split()), {}
    for pattern, test in OF_NUMBERS:
        for found in re.findall(pattern, text):
            tests = numbers.setdefault(float(found.replace(",", "")), [])
            if test not in tests and not (test.endswith("than") and {"more than": "at most", "less than": "at least"}[test] in tests):  # "no more than 5" holds "more than 5"
                tests.append(test)
    dates = [(OF_DATES[word], "-".join(filter(None, (year, month and f"{MONTHS.index(month) + 1:02}", month and day and f"{int(day):02}")))) for word, day, month, year in re.findall(rf"\b(before|after|since) {DATE}", text)]
    return numbers, dates


def _number(one):
    value = re.sub(r"[,£%\s]", "", str(one["value"]))
    return float(value) if re.fullmatch(r"\d+(\.\d+)?", value) else None


def comparisons(question, filters, kind_of):
    """"More than 25" in the question and "is 25" in the plan: then the words of the question count, when they allow only one reading. kind_of: gives the kind of a field."""
    numbers, dates = _said(question)
    changed = []
    for one in filters:
        kind = kind_of(one["field"])
        if one["test"] == "is" and kind in ("number", "money") and len(numbers.get(_number(one), [])) == 1:
            one = one | {"test": numbers[_number(one)][0]}
        elif one["test"] == "is" and kind == "date" and len(dates) == 1:
            one = one | {"test": dates[0][0], "value": dates[0][1]}
        changed.append(one)
    return changed


def unclear(question, filters, kind_of):
    """A sentence when the words allow more than one comparison and the plan chose none of them. Then nobody may guess."""
    numbers, dates = _said(question)
    for one in filters:
        kind = kind_of(one["field"])
        tests = numbers.get(_number(one), []) if kind in ("number", "money") else sorted({test for test, _ in dates}) if kind == "date" else []
        if one["test"] == "is" and len(tests) > 1:
            return f'The question says {" and ".join(tests)} for {one["field"]}. Choose the comparison that belongs to it.'
    return None


def without_the_client(filters, names_the_client):
    """The app keeps to the client by itself, so a condition with only the name of this client would find nothing."""
    return [one for one in filters if not (one["test"] in ("is", "contains") and names_the_client(str(one["value"])))]


def either(question, filters):
    """No record has two values in one field. So two of them, such as "is Letter" and "is Email", mean either of them.
    With the word "or", this also counts for two conditions about the same fact, such as "expired" and "expires before June"."""
    joined, says_or = [], re.search(r"\bor\b", question.lower())
    for one in filters:
        partner = next((n for n, other in enumerate(joined) if other["field"] == one["field"] and other["test"] == one["test"] == "is" or says_or and _fact(other) == _fact(one)), None)
        if partner is None:
            joined.append(one)
        else:
            joined.insert(partner + 1, one | {"or": True})
    return joined


def _fact(one):
    return SAME_FACT.get(one["field"], one["field"])


# Do the conditions and the list come from the words of the question?

SMALL = set("""a about above after all am an and any are as at be been before below but by can could did do does each ever every for from had has have he her him his how i if in is it its last long many me
more most much my next no not of on one or our out over she since so some still than that the their them there they this to today under up us was we were what when where which who whom whose why will with
would yet you your show give list find tell clients client longest latest highest lowest first newest oldest biggest largest smallest people person thing things""".split())
SAME_WORDS = {"phone": ["call", "called", "phoned", "rang"], "letter": ["post", "wrote"], "email": ["mail", "wrote"]}
PHONES = {"telephone", "mobile", "contact", "cell"}
NOT_THERE = re.compile(r"\b(no|not|never|nobody|nothing|without|missing|empty|yet|still|unpaid|unfinished|open)\b|n't\b")
A_TIME = re.compile(rf"\d|\b({'|'.join(MONTHS)}|today|yesterday|tomorrow|week|month|year|recent|recently|new|old|now)\b")
SPELLED = "zero one two three four five six seven eight nine ten eleven twelve".split()
ASKED_FOR = re.compile(r"\b(?:which|what)(?:'s| is| was| are| were)?(?: the| our| their| his| her| its)? ((?:[\w'’-]+ ?){1,5})")
PLAINLY = re.compile(r"\b(?:what|which) (?:is|are|was|were) (?:the|his|her|their) ((?:[\w'’-]+ ){0,4}[\w'’-]+) (?:of|for)\b|\b(?:what|which)(?: is| are| was| were|'s) (?:[\w'’-]+ ){0,2}[\w-]+['’]s? ((?:[\w'’-]+ ){0,3}[\w'’-]+)$"
                     r"|\b(?:what|which) ((?:[\w'’-]+ ){0,3}[\w'’-]+) (?:did|does|do|has|have|is|was)\b")
HOW_MANY = re.compile(r"\bhow many ((?:[\w'’-]+ ){0,2}[\w'’-]+) (?:did|does|do|has|have|had|is|are|was|were)\b")
OTHER_WAYS = (re.compile(r"\b(?:who|when|where)(?: is| are| was| were|'s) (?:[\w'’-]+ ){0,3}[\w-]+['’]s? ((?:[\w'’-]+ ){0,3}[\w'’-]+)$"),
              re.compile(r"\b(?:does|do|did|has|have) .*?\b(?:have|got|own) (?!to\b)(?:an? |any |some )?((?:[\w'’-]+ ){0,2}[\w'’-]+)$"))
YES_OR_NO = re.compile(r"^(?:is|are|was|were|does|can|isn['’]t|doesn['’]t)\b|\b(?:if|whether) .+ (?:is|are|was|were|does|can)\b")
HOW_IS = re.compile(r"^how (?!many\b|much\b|long\b)[\w-]+ (?:is|are|was|were)\b")
OF_THE_FORM = {"how", "whether", "know", "isn", "doesn", "t", "live", "lives", "work", "works", "ours", "ever", "already", "really"}  # "live" and "work" ask for the country, the address or the job, which we hold
FROM_A_COUNTRY = {word.lower() for words in FILE["other_words"]["countries"].values() for word in words} | set("african arab asian european foreign".split())  # we hold the nationality as the name of the country
VAGUE = set("question questions thing things problem problems issue issues news information info detail details kind kinds sort sorts type types topic topics happened request requests promise promises matter subject else wrong reason reasons time times pound pounds day days week weeks month months year years hour hours minute minutes second seconds".split())
ENDS = set("did do does of is was are were have has had for in on at by to from with can could will would about we they he she it i you made make came come goes go".split())


def words_of(text):
    return re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", re.sub(r"['’]s\b", "", str(text).lower()))


def alike(one, other):
    """owns and owner, charged and charge. Short words must be the same."""
    if one == other:
        return True
    same = next((n for n, (a, b) in enumerate(zip(one, other)) if a != b), min(len(one), len(other)))
    return same >= 3 and same >= 0.7 * max(min(len(one), len(other)), 4) and max(len(one), len(other)) - same <= 4


def names(question, words):
    """Does the question use one of these words?"""
    asked = [word for word in words_of(question) if word not in SMALL]
    return any(alike(one, other) for one in asked for text in words for other in words_of(text) if other not in SMALL)


def from_nowhere(question, one, field):
    """True when no word of the question leads to this condition. field: of fields.json."""
    text, value = question.lower(), str(one["value"])
    if names(question, [field.name]) or any(all(names(question, [word]) for word in words_of(other) if word not in SMALL) for other in field.words):  # all words of "why they called"
        return False
    if one["test"].endswith("empty"):
        return not NOT_THERE.search(text)
    if field.kind == "date":
        return not A_TIME.search(text)
    if field.kind in ("number", "money"):
        digits = re.sub(r"[^\d.]", "", value)
        return digits not in re.sub(r"(?<=\d),(?=\d)", "", text) and not (digits.isdigit() and int(digits) < len(SPELLED) and SPELLED[int(digits)] in text)
    if value in ("Yes", "No"):
        return True
    return not names(question, [value, *SAME_WORDS.get(value.lower(), [])])


def better_list(question, part, lists, people=()):
    """The name of the list that the words of the question name much more clearly than the chosen one, or nothing.
    lists: {name: (its own words, words of its fields)}. people: words of names, which say nothing about a list."""
    asked = {word for word in words_of(question) if word not in SMALL and word not in people}

    def score(name):
        own, of_fields = lists[name]
        return sum(3 if _any_alike(word, own) else 1 if _any_alike(word, of_fields) else 0 for word in asked)
    best = max(lists, key=score)
    return best if score(best) and score(part) == 0 or score(best) >= score(part) + 3 else None


def _any_alike(word, texts):
    return any(alike(word, other) for text in texts for other in words_of(text) if other not in SMALL)


def not_held(question, lists, people=()):
    """The thing that a question asks for, when no list, field or choice has a word like it: "Which favourite colour ..." gives "favourite colour".
    lists: as in better_list. people: words of names."""
    known = [text for own, of_fields in lists.values() for text in [*own, *of_fields]]
    for phrase in _asked_for(question, people):
        if not _any_alike(phrase[-1], known) or phrase[-1] == "number" and _no_such_number(phrase, lists):
            return " ".join(phrase)
    return None


def number_not_held(question, lists, people=()):
    """"Library card number", when we hold no such number. A number of ours must never be given in its place, so nobody asks the model about this."""
    return next((" ".join(phrase) for phrase in _asked_for(question, people) if phrase[-1] == "number" and _no_such_number(phrase, lists)), None)


def detail_not_held(question, lists, people=(), countable=()):
    """The detail of a named client that the question asks for, such as "blood group", when no field or choice of ours has a word like it. The question must ask for it plainly:
    "What is the ... of", "What is Anna's ...", "Which ... did Anna ...", "How many ... does Anna have", "Who is Anna's ..." or "Does Anna have a ...". A vague word, such as "news" or "problems", is no detail.
    countable: the words for what we have records of. "How many ..." needs one of these, because a word that only describes a field, such as the age, names nothing that can be counted."""
    text = " ".join(question.lower().replace("?", " ").split())
    own_words = {word.rstrip("s") for own, _ in lists.values() for text in own for word in words_of(text)}
    known = [word for own, of_fields in lists.values() for word in [*own, *of_fields]]
    for found in (one for pattern in (PLAINLY, HOW_MANY, *OTHER_WAYS) for one in pattern.finditer(text)):
        for phrase in _asked_for("which " + next(filter(None, found.groups())), people):
            if phrase[-1] not in PHONES and not _any_alike(phrase[-1], countable if countable and found.re is HOW_MANY else known) and phrase[0].rstrip("s") not in own_words and phrase[-1] not in VAGUE:
                return " ".join(phrase)
    return None


def nothing_like_it(question, lists, people=(), held=()):
    """For a question about a named client in the form "Is Anna ...?", "Does Anna ...?", "How ... is Anna?" or "... if Anna is ...": the words that it asks about, when none of them is like a word of ours.
    held: the words that stand in the records of this client, and the short values of all records. A question with a number or a date is left to the plan."""
    text = " ".join(question.lower().replace("?", " ").split())
    if not YES_OR_NO.search(text) and not HOW_IS.search(text) or re.search(r"\d", text):
        return None
    words = [word for word in words_of(text) if word not in SMALL | ENDS | VAGUE | OF_THE_FORM and word not in people]
    known = [text for own, of_fields in lists.values() for text in [*own, *of_fields]]
    return " ".join(words) if words and not any(word in FROM_A_COUNTRY or _any_alike(word, known) or any(alike(word, other) for other in held) for word in words) else None


def yes_or_no(question):
    return bool(YES_OR_NO.search(" ".join(question.lower().split())))


def _asked_for(question, people):
    text = " ".join(question.lower().replace("?", " ").split())
    phrases = [found[1] for found in ASKED_FOR.finditer(text)] + re.findall(r"((?:[\w'’-]+ ){1,3}numbers?)\b", text)
    for one in phrases:
        phrase = []
        for word in one.split():
            if word in ENDS:
                if phrase:
                    break
                continue
            phrase.append(re.sub(r"['’]s$", "", word))
        phrase = [re.sub(r"^numbers$", "number", word) for word in phrase if word not in SMALL and word not in people and not re.search(r"\d", word)]
        if phrase:
            yield phrase


def _no_such_number(phrase, lists):
    """The word before "number" must be a list, such as "client number", or stand with "number" in one field, such as "phone number"."""
    if len(phrase) < 2:
        return False
    word = phrase[-2]
    # The last word of a list's name is the thing itself: "card holder" would be a person, and "card number" is not the number of a client
    return not any(word.rstrip("s") in [[other for other in words_of(text) if other not in SMALL][-1].rstrip("s") for text in own if set(words_of(text)) - SMALL] or any("number" in words_of(text) and word in words_of(text) for text in of_fields)
                   or word in PHONES and any("telephone" in words_of(text) for text in of_fields) for own, of_fields in lists.values())


def problems(question, filters, fields, lists, people=()):
    """Why this plan does not fit the words of the question: the reasons in plain words, for the AI model. fields: {name: field}."""
    found = []
    for one, better in zip(filters, comparisons(question, filters, lambda name: fields[name].kind)):
        if one["test"] != better["test"]:
            found.append(f'The question does not say "{one["test"]}" for {one["field"]}. It says "{better["test"]}" {better["value"]}.')
        if from_nowhere(question, one, fields[one["field"]]):
            found.append(f'No word of the question leads to the condition on {one["field"]}. Leave it out, unless the question asks for it.')
    missing = not_held(question, lists, people)
    if missing:
        found.append(f'No list has a field for "{missing}". If the question asks for a detail that no field holds, choose "{NOT_LISTED}" under show.')
    return found
