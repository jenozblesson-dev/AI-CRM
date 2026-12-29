"""Is every main word of the question covered by the search plan? (section 7, "Every main word is covered")

A field with a similar meaning can give a list that looks true, although we do not hold what was asked. So a word that nothing in the plan is about sends the plan back once,
and then the answer is the fixed message. The words that do not count are general English. The other words for fields and countries stand in rules.json.
"""
import re

from rapidfuzz import fuzz

from app import plan_check
from app.naming import ALIKE, NO_NAME, TITLES
from app.rules import FILE

OF_LISTS, OF_FIELDS, OF_COUNTRIES = (FILE["other_words"][name] for name in ("lists", "fields", "countries"))
PLACES = ("country", "nationality")  # the keys of the fields that hold the name of a country
COUNTING = set("""add added adding addition total totals totalled altogether average averages sum sums less fewer lesser greater more least minimum maximum exactly around roughly about only just both either neither
older younger earlier later longer shorter higher lower bigger smaller larger nearest closest next previous top bottom percent per half once twice times amount amounts number numbers overall combined
one two three four five six seven eight nine ten eleven twelve single several few lots lot""".split())
TIME = set("today tomorrow yesterday week weeks weekly month months monthly year years yearly day days daily morning afternoon evening night recent recently now currently current moment past future soon ago already then during between until till end beginning start spring summer autumn winter quarter date dates".split())
GENERAL = set("""went gone going one-off someone somebody something somewhere anyone anybody anything anywhere everyone everybody everything nobody none nothing no-one other others another same such rest whats whos wheres hows im ive id please thanks thank
hello hi hey ok okay yes must may might shall should ought cannot dont doesnt didnt isnt arent wasnt havent hasnt hadnt wont wouldnt
get gets got gotten getting give gives gave given giving take takes took taken taking put puts putting keep keeps kept keeping hold holds holding see sees saw seen look looks looked looking know knows knew known think thinks thought
say says said ask asks asked asking want wants wanted wanting need needs needed needing use uses used using try tries tried let lets seem seems seemed appear appears happen happens happened mean means meant bring brings brought send sends sent sending
belong belongs belonged concern concerns relate related regarding involve involved include includes included including contain contains based turn turns turned become becomes set sets leave leaves left stay stays
through via out off away back around together with without within across along also too very quite really actually exactly currently even maybe perhaps ever yet still again so far
record records recorded entry entries item items list lists listed row rows name names named called detail details information info data system file files crm database customer customers client clients our ours""".split())


IRREGULAR = {form: verb for verb, forms in {
    "write": "wrote written", "pay": "paid", "speak": "spoke spoken", "tell": "told", "say": "said", "meet": "met", "send": "sent", "leave": "left", "buy": "bought", "sell": "sold", "hear": "heard",
    "choose": "chose chosen", "begin": "began begun", "withdraw": "withdrew withdrawn", "hold": "held", "come": "came", "go": "went gone", "ring": "rang rung", "build": "built", "make": "made", "do": "did done"}.items() for form in forms.split()}


def _stem(word):
    """"Withdrawals", "withdrawal" and "withdraw" have one stem. "Account" and "accountant" have two, because they name different things."""
    word, before = IRREGULAR.get(word, word), None
    while word != before:
        before = word
        for end in ("ations", "ation", "als", "al", "ings", "ing", "ers", "er", "ies", "ied", "ed", "es", "s", "ly"):
            if word.endswith(end) and len(word[:-len(end)]) > 2 and not word.endswith("ss"):
                word = word[:-len(end)] + ("y" if end in ("ies", "ied") else "")
                break
    if len(word) > 3 and word[-1] == word[-2]:
        word = word[:-1]
    return word[:-1] if len(word) > 3 and word[-1] in "ey" else word


def same(one, other):
    return one == other or _stem(one) == _stem(other)


def countries(text):
    """The countries that a word such as "German" stands for. Nothing when the text is no such word, or already the name of a country."""
    text = " ".join(re.sub(r"^the ", "", text.lower().strip()).split())
    if text in {name.lower() for name in OF_COUNTRIES}:
        return []
    return [name for name, words in OF_COUNTRIES.items() if text in {form for word in words for form in (word.lower(), word.lower() + "s")}]


def with_countries(filters, field_of):
    """"German" becomes "Germany" for a country or a nationality, and "German or French" becomes two conditions. field_of: gives the field of a name."""
    changed = []
    for one in filters:
        field = field_of(one["field"])
        value = str(one["value"]).strip()
        if not field or field.key not in PLACES or one["test"].endswith("empty") or not value:
            changed.append(one)
            continue
        whole = countries(value) or ([value] if value.lower() in {name.lower() for name in OF_COUNTRIES} else [])
        parts = [value] if whole else [part.strip() for part in re.split(r",|/|\bor\b|\band\b", value) if part.strip()]
        found = whole or [name for part in parts for name in countries(part) or [part]]
        test = "is" if one["test"] == "contains" and all(name in OF_COUNTRIES for name in found) else one["test"]
        changed += [one] if found == [value] and test == one["test"] else [one | {"test": test, "value": name} for name in found]
    return changed


def not_covered(question, plan, part, client_words=(), people=()):
    """The main words of the question that no list, field, value or name of this plan is about.
    plan: {"filters": [(field, name of its other list or nothing, value)], "show": [the same without a value]}. client_words: of the name of the client that the app searches for. people: words of all names, also of staff."""
    used = [*plan["filters"], *plan["show"]]
    choices = {word for field in part.fields.values() for choice in field.choices for word in plan_check.words_of(choice)}
    words = {word for text in (part.name, *part.words) for word in plan_check.words_of(text)}
    known = set(OF_LISTS.get(part.name, ())) | {word for word in words if not any(same(word, other) for other in choices)} | set(plan_check.words_of(part.name))  # "owner" is a role: the plan must look for it
    for field, other, value in used:
        known |= {word for text in (field.name, *field.words, *OF_FIELDS.get(field.name, ()), *((other.name, *other.words) if other else ())) for word in plan_check.words_of(text)}
        known |= {word for text in (value or "", *(field.choices if value else ()), *plan_check.SAME_WORDS.get(str(value).lower(), ()), *(OF_COUNTRIES.get(value, ()) if field.key in PLACES else ())) for word in plan_check.words_of(text)}
    known |= {part for word in known for part in word.split("-")}  # "sign-in"
    if client_words:  # one client: the table shows every field of the list when the plan names none
        names = {*client_words}
        if not plan["show"]:
            known |= {word for field in part.fields.values() for text in (field.name, *field.words, *OF_FIELDS.get(field.name, ())) for word in plan_check.words_of(text)}
    else:
        names = set()
    names |= {*people, *TITLES}
    asked = plan_check.words_of(question)
    main = [word for word in dict.fromkeys(asked) if not _general(word) and not _a_name(word, names)]
    missing = [word for word in main if not any(same(word, other) for other in known)]
    if client_words:
        missing = [word for word in missing if word not in NO_NAME]
    times = [word for word in asked if word in plan_check.MONTHS and word != "may" or re.fullmatch(r"(19|20)\d\d", word)]
    if times and not any(field.kind == "date" and value for field, _, value in plan["filters"]) and not set(times) & known:
        missing += [word for word in dict.fromkeys(times) if not client_words]
    return missing


def _general(word):
    return word in plan_check.SMALL | plan_check.ENDS | plan_check.VAGUE | COUNTING | TIME | GENERAL or word in plan_check.MONTHS or any(sign.isdigit() for sign in word)


def _a_name(word, names):
    return any(name in (word, word.rstrip("s")) or len(word) > 4 and fuzz.ratio(word, name) >= ALIKE for name in names)


def main_words(question, people=()):
    """The words of a question that say what it is about."""
    return [word for word in dict.fromkeys(plan_check.words_of(question)) if not _general(word) and not _a_name(word, {*people, *TITLES})]
