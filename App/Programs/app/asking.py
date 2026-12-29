"""The Ask box: how a question in plain words becomes an answer, from the client records, the company documents, the complaints and the AML reviews.

1. A fixed rule stops questions about AML information and about the reason for a hold.
2. For each thing that is asked, the AI model chooses one entry from the list of what we hold, or "Not held". It also says which list the question is about, and which client.
3. The AI model fills in a search plan with these entries. search.py checks it, and a plan that does not fit goes back at most twice. coverage.py checks that every main word
   of the question is covered. If not, nothing is shown.
4. search.py searches, with the access of this person. others.py reads what stays in another tool. When a question asks if something was right, the
   company assistant gives the rule for it.
5. The AI model writes one to three sentences from the rows. checking.py compares them with the rows.
"""
import json
import re
import time
from dataclasses import dataclass, field

from app import access, checking, computed, coverage, plan_check, search, spreadsheet
from app.model import ModelStopped, NoUsableAnswer, choice, form
from app.naming import Naming
from app.neighbours import NotOpen
from app.pages import day, shown_text
from app.records import Hidden, OnePersonAtATime
from app.rules import TODAY
from app.texts import say

AML_LIST, HOLD_LIST = "AML rating, risk, review or screening", "The reason why a payment is on hold"
DOCUMENTS, NONE = "Company rules and procedures", "None of these"
OTHER_LISTS = {  # what the model reads about each list that is not in fields.json
    AML_LIST: "how risky a client is, checks against money laundering, sanctions",
    HOLD_LIST: "why we do not pay it out",
    DOCUMENTS: "what our own rules say, for example how something must be done. No client is needed for the answer",
    NONE: "it has nothing to do with our clients or our company"}
SOURCES = {AML_LIST: "aml", HOLD_LIST: "hold", DOCUMENTS: "documents", NONE: "nothing"}
FIXED = {"hold": "hold_reason_not_shown", "nothing": "nothing_found", "not understood": "not_understood"}  # {source: name in texts.json}

# The first net for AML questions. The model is the second one. A question too many is safe, one too few is not
ABOUT_AML = re.compile(r"""\baml\b|launder|\bmlro\b|\brat(ed|ing|ings)\b|\brisk|\bscreen(ed|ing)|sanction|politically|\bpeps?\b|due\ diligence|suspicio|suspect|watch\ ?list
    |adverse|bad\ news|enhanced\ check|level\ of\ checks|\b(high|standard)\ (or|and)\ (high|standard)\b|\b(high|standard)\ clients?\b|\bclients?\ (is|are)\ (high|standard)\b""", re.X | re.I)
REVIEWS = re.compile(r"\breview(s|ed)?\b", re.I)
HELD = re.compile(r"\b(on\ hold|held|holding|hold)\b", re.I)
WHY = re.compile(r"\bwhy\b|\breasons?\b|\bhow come\b|\bwhat('s| is| was) (wrong|the hold)|\bwhat for\b|\bexplain\b", re.I)


FOLLOWS = re.compile(r"^\W*(and|what about|how about|also|but|or|then|only|same)\b", re.I)
THIS_ONE = re.compile(r"\b(he|she|they|him|her|them|his|their|those|these|this client|the client|this person|this company|this trust)\b")
IN_GENERAL = re.compile(r"\b(clients|customers|people|everyone|everybody|anyone|anybody|nobody|who|whose|all|every|each|any client|which client)\b")
JUDGES = re.compile(r"""\b(correct(ly)?|wrong(ly)?|properly|right\ (answer|thing|amount|information|advice)|allowed\ to|supposed\ to|should\ (we|they|he|she|it)\ have|according\ to|in\ line\ with
    |against\ (our|the)\ rules?|our\ (rules?|polic(y|ies)|procedures?))\b""", re.X | re.I)  # the answer needs a rule of the company next to the record
BROAD = re.compile(r"\b(what happened|what('s| is| was) going on|what do we know|everything|tell me about|summary|summarise|overview)\b", re.I)
NOT_OPEN = {"complaints": "complaints_not_open", "aml": "aml_not_open", "documents": "documents_not_open", "applications": "applications_not_open"}
LINES_TO_JUDGE = ("contacts", "support_notes")  # what a client said or needs can decide which rule counts
SHORT = 10  # words of a follow-up question that has no word such as "and" in front


AML_PART = "AML review"
NOT_HELD = "Not held"  # always the last entry of the list that the model chooses from
HOW_MUCH = re.compile(r"\bhow much\b|\btotal\b|\baltogether\b|\bin all\b|\bsum\b|\bwhat (did|do|have|had|has) .*\b(cost|charged?|pay|paid)\b", re.I)
OTHERS_TOO = re.compile(r"\b(others?|else|besides|apart from|except|both|together)\b", re.I)  # then the question is not only about the one person that it names


def about_aml(question):
    return bool(ABOUT_AML.search(question) or REVIEWS.search(question) and "support" not in question.lower())


def about_the_reason_for_a_hold(question):
    return bool(HELD.search(question) and WHY.search(question))


NAMES = ("full_name", "client_name")
SHORT_VALUE = 4  # words


@dataclass
class Answer:
    text: str
    result: search.Result = None  # the rows and how the question was read
    clients: list = None  # when a name fits more than one client
    more: list = field(default_factory=list)  # results from other lists that belong to the answer
    rule: dict = None  # what the company documents say: {"text", "sources": [{"document", "section"}]}
    left_out: list = field(default_factory=list)  # a sentence for each source that could not be opened
    total: str = ""  # a sentence with a total that code added up
    final: bool = False  # code wrote the whole answer, so the AI model writes no sentences
    reading: str = ""  # how the question was read, when the search found no record or could not be built

    def results(self):
        return [one for one in (self.result, *self.more) if one]


class NoPlan(NoUsableAnswer):
    """No plan of the model passed the fixed checks. raw: the last one that it gave."""
    def __init__(self, raw):
        super().__init__("No plan fits.")
        self.raw = raw


def uses_aml(read):
    """Does this reading need group G? Then its answer is never kept, also not in the memory of the app."""
    raw = read.get("raw") or {}
    names = [read.get("part") or "", *raw.get("show", []), raw.get("of", ""), *(one["field"] for one in raw.get("filters", []))]
    return read["source"] == "aml" or any(name == AML_PART or name.startswith(f"{AML_PART}: ") for name in names)


class Asker:
    def __init__(self, records, model, staff_names=()):
        self.records, self.model, self.naming = records, model, Naming(records, staff_names)
        self.own = {part.name: part for part in records.fields.parts.values()}
        self.parts = {part.name: part for part in records.fields.everything().values()}
        self.words = {name: ([name, *part.words], [text for one in self._fields(part) for text in (one.name, *one.words, *one.choices)]) for name, part in self.parts.items()}
        # What can be counted: the things of a list, and what a field names or offers as a choice. Other words of a field only describe it, such as "how old" for the age
        self.countable = [text for part in self.parts.values() for text in [part.name, *part.words, *(text for one in self._fields(part) for text in (one.name, *(one.words if one.kind == "choice" else ()), *(set(one.choices) - {"Yes", "No"})))]]

    def held(self, client):
        """The words in the records of this client, and those of the short values of everybody, such as a role or a job. Only code looks at them, and only to know if a question can be about something that we hold."""
        found = set()
        for part in self.records.fields.parts.values():
            for row in self.records.database.rows(part.key):
                own = row.get("client_id") == client
                found |= {word for key in part.fields if (value := row.get(key)) is not None and (own or len(str(value).split()) <= SHORT_VALUE) for word in plan_check.words_of(value)}
        return found - plan_check.SMALL

    def named(self, text):
        return self.naming.find(text)

    def near(self, question):
        """The lists of other tools that the question names, such as "complained". Only then the model gets their fields next to those of our own lists."""
        return [part for name, part in self.parts.items() if name not in self.own and plan_check.names(question, [name, *part.words])]

    def lists(self, question):
        """{name: its words} of the lists that the words of this question can be compared with."""
        return {name: words for name, words in self.words.items() if name in self.own or self.parts[name] in self.near(question)}

    # Before step 1: what a short question leaves out

    def subject(self, question, page):
        """The client whose page is open, when the question names nobody and does not ask about clients in general."""
        words = question.lower()
        if not page or re.search(r"\bfw\d", words) or {re.sub(r"['’]s?$", "", word) for word in re.findall(r"[^\W\d_][\w'’-]*", words)} & self.naming.words():
            return None
        return page if THIS_ONE.search(words) or not IN_GENERAL.search(words) else None

    def whole_question(self, question, earlier, page=None):
        """A short follow-up question, such as "and in December?", written out in full from the last questions of the same person. Nothing for any other question.
        A name, date or number that nobody typed is refused, and then the question stays as it is."""
        if not earlier or not FOLLOWS.search(question) and (page or len(question.split()) > SHORT or not THIS_ONE.search(question.lower()) or self.subject(question, "nobody") is None):
            return None
        typed = "\n".join([*earlier, question])
        text = f"""A member of staff of an investment company asked these questions, one after the other:
{chr(10).join(f"{n}. {one}" for n, one in enumerate(earlier, 1))}

Now they ask: "{question}"

Write this last question out in full, so that it can be read without the others. Keep everything from the question before it that the last one does not change. Add nothing else, and do not answer it."""
        try:
            whole = self.model.ask(text, form(whole_question={"type": "string"}), lambda answer: "" if checking.fits(answer["whole_question"], typed, None, self.naming.words()) else "Use only names, dates and numbers from the questions.", 100)["whole_question"].strip()
        except NoUsableAnswer:
            return None
        return whole if whole.lower().strip(" ?") != question.lower().strip(" ?") else None

    # Step 1 to 3: the question becomes a plan

    def understand(self, question, account, client_id=None):
        """What the question asks for, as plain values that can be kept. It holds no answer. This does not decide what the person may see.
        "waits": the person sees this reading first, and presses "Search". ask() does not wait, for the test runs."""
        may = access.of(account)
        if about_aml(question) and not may.aml:
            return {"source": "aml"}
        if about_the_reason_for_a_hold(question):
            return {"source": "hold"}
        try:
            parts, others = self._open_lists(may)
            picked = self._pick(question, parts, others)
            if picked["about"] in SOURCES:
                return {"source": SOURCES[picked["about"]]} | ({"question": question} if picked["about"] == DOCUMENTS else {})
            if picked["not_held"]:
                return {"source": "nothing", "not_held": picked["not_held"]}
            part = parts[picked["about"]]
            read = {"source": "records", "part": part.name, "client": client_id, "person": None, "raw": None}
            if "client_id" not in part.fields:  # it says nothing about clients
                return self._planned(question, read | {"client": None}, picked["entries"], may)
            if "A" not in may.groups:
                return read
            if not client_id:
                fits = self.named(question if re.search(r"\bfw\d+", question, re.I) else picked["name"])
                if fits == []:
                    return {"source": "nothing"}
                if fits and len(fits) > 1:
                    return {"source": "which", "name": picked["name"]}
                if fits:
                    read["client"], read["person"] = fits[0]
            if may.one_at_a_time and not read["client"]:
                return {"source": "which", "name": ""}
            lists = self.lists(question)
            if plan_check.number_not_held(question, lists, self.naming.words()) or read["client"] and plan_check.detail_not_held(question, lists, self.naming.words(), self.countable):
                return {"source": "nothing"}
            if read["client"] and plan_check.nothing_like_it(question, lists, self.naming.words(), self.held(read["client"])):
                return {"source": "nothing"}
            if read["client"] and plan_check.yes_or_no(question) and not JUDGES.search(question):
                read["yes_or_no"] = True
            if read["client"]:
                read["person"] = read["person"] or self._person_in(question, read["client"])
            rest = {name: about for name, about in parts.items() if name != part.name}
            read = self._planned(question, read, picked["entries"], may, lambda first: self._from_another_list(question, first, rest, others, may))
            return read | ({"total": True} if HOW_MUCH.search(question) and read["source"] == "records" else {})
        except NoUsableAnswer:
            return {"source": "not understood"}

    def _from_another_list(self, question, read, rest, others, may):
        """The same question with a plan for another list, when that finds something and covers the question."""
        try:
            picked = self._pick(question, rest, others, again=True)
            if picked["about"] not in rest or picked["not_held"]:
                return None
            second = read | {"part": picked["about"], "raw": self.plan(question, rest[picked["about"]], read["client"], may, picked["entries"])}
        except NoUsableAnswer:
            return None
        return second if self._rows(second, may) and not second["raw"]["not_covered"] else None

    def _planned(self, question, read, entries, may, another=None):
        """The reading with its plan. When no plan fits, one of two (section 7, "Two different messages"): the person builds the search ("build"), because the question asks for something that we hold,
        or the fixed message ("nothing"), because a main word is covered by nothing. another: gives a plan for another list, or nothing."""
        part = self.parts[read["part"]]
        try:
            read = read | {"raw": self.plan(question, part, read["client"], may, entries)}
        except NoPlan as stopped:
            raw = self._usable(part, stopped.raw, may)
            missing = self._not_covered(question, part, read["client"], may, raw, self._fields_for(part, read["client"], question))
        else:
            if another and self._other_list_needed(read, may):
                read = another(read) or read
            raw, part = read["raw"], self.parts[read["part"]]
            if not raw["not_covered"] and search.NOT_LISTED not in [*raw["show"], raw["of"], *(one["field"] for one in raw["filters"])]:
                return read
            missing = raw["not_covered"] or self._not_covered(question, part, read["client"], may, raw, self._fields_for(part, read["client"], question))
            raw = self._usable(part, raw, may)
        if not self._open_and_held(question, part, read["client"], missing, entries, may):
            return {"source": "nothing", "not_held": missing}
        return read | {"source": "build", "raw": raw}

    def _open_and_held(self, question, part, client_id, missing, entries, may):
        """Are these words covered by the entries that the model chose from the list of what we hold, and may this person see all of them? The words are compared with fixed tables, and not with what the model says."""
        chosen = [(self.parts[name], next((one for one in self._fields(self.parts[name]) if one.name == field), None)) for name, _, field in (entry.partition(": ") for entry in entries)]
        for own in {one.key: one for one in (part, *(one for one, _ in chosen))}.values():
            open_fields = {*self.records.visible(own.key, may), *computed.FIELDS.get(own.key, {})}
            if not self.records.visible(own.key, may) or any(field and field.key not in open_fields for one, field in chosen if one is own):
                return False
        used = [(field, None if one is part else one, value) for one, field in chosen if field for value in (field.choices or ["date" if field.kind == "date" else None])]
        return not set(missing) & set(coverage.not_covered(question, {"filters": used, "show": used}, part, self._words_of_client(client_id), self._names_of_people()))

    def _usable(self, part, raw, may):
        """What a person can go on with: each part of the plan that fits by itself and that this person may see."""
        def fits(**one):
            whole = {"filters": [], "do": "List", "of": "", "show": [], "client": ""} | one
            try:
                plan = search.read(part.name, whole, self.records.fields)
                if plan.not_listed:
                    return False
                search.allowed(plan, self.records, may)
            except (search.BadPlan, Hidden, KeyError, TypeError, ValueError):
                return False
            return True
        raw = raw or {}
        filters = [one for one in raw.get("filters", []) if fits(filters=[{key: value for key, value in one.items() if key != "or"}])]
        filters = [{key: value for key, value in one.items() if n or key != "or"} for n, one in enumerate(filters)]  # nothing stands before the first one
        do, of = raw.get("do", "List"), raw.get("of", "")
        do, of = (do, of) if fits(do=do, of=of) else ("List", "")
        return {"filters": filters, "do": do, "of": of, "show": [name for name in raw.get("show", []) if fits(show=[name])], "corrected": [], "client": ""}

    def _pick(self, question, parts, others, again=False):
        """{"about": list, "name": client, "entries": [what is asked], "not_held": [words of the question that ask for something that we do not hold]}"""
        entries = self.entries(parts)
        thing = form(words={"type": "string"}, entry=choice([*entries, NOT_HELD]))
        picked = self.model.ask(self.pick_text(question, parts, others), form(things={"type": "array", "minItems": 1, "maxItems": 5, "items": thing}, about=choice([*parts, *others]), name={"type": "string"}),
                                self._check_pick(parts, others, None if again else question, question), 300)
        held = [one["entry"] for one in picked["things"] if one["entry"] != NOT_HELD]
        return {"about": picked["about"], "name": picked["name"], "entries": list(dict.fromkeys(held)), "not_held": [one["words"] for one in picked["things"] if self._asks_for_nothing_of_ours(one, question, picked["name"])]}

    def _asks_for_nothing_of_ours(self, thing, question, name):
        """"Not held" counts only for words that stand in the question and name something. "How many" or the name of a client is nothing that could be held or not."""
        asked = coverage.main_words(question, self._names_of_people() | {*plan_check.words_of(name)})
        return thing["entry"] == NOT_HELD and not JUDGES.search(thing["words"]) and any(word in asked for word in plan_check.words_of(thing["words"]))

    def _names_of_people(self):
        """The words of the names of linked people and staff. The name of a company holds plain words, such as "bank", so it counts only when the question names this company."""
        people = [row["full_name"] for row in self.records._all("people")] + [row["main_contact"] or "" for row in self.records._all("clients")]
        return {word for name in people for word in plan_check.words_of(name)} | {word for name in self.naming.staff for word in name}

    def entries(self, parts):
        """{entry: its other words} of everything that we hold: each list, and each of its fields. It comes from fields.json. The number of the client is named only once."""
        listed = {}
        for name, part in parts.items():
            listed[name] = part.words
            listed |= {f"{name}: {one.name}": one.words for one in self._fields(part) if one.key != "client_id" or part.key == "clients"}
        return listed

    def _open_lists(self, may):
        """The lists that this person may ask about. Only the AML team gets the list with the AML reviews. For everyone else it leads to the fixed message."""
        parts = {name: part for name, part in self.parts.items() if name != AML_PART or may.aml}
        return parts, {name: about for name, about in OTHER_LISTS.items() if name != AML_LIST or not may.aml}

    def _also(self, question, read, may):
        """What else the answer needs, next to the records of the first search: a rule of the company, lines of the same client that decide which rule counts, or their complaints."""
        part = self.parts[read["part"]]
        if not read["client"] or not (JUDGES.search(question) or BROAD.search(question)):
            return {}
        if not JUDGES.search(question):
            complaints = self.records.fields.others.get("complaints")
            return {"also": {"complaints": None}} if complaints and part.key != "complaints" and self.records.visible("complaints", may) else {}
        result = self._result(read, may)
        if not result or not result.rows or search.timed(part) and any(key in search.TIMES for key, _, _ in result.columns):  # with the time allowed, the reading already names the rule
            return {}
        return {"rule": self.rule_question(question), "also": self.lines_to_judge(question, part, read["client"], may)}

    def rule_left_out(self, question, before, read, account):
        """Would the AI model have looked up a rule of the company, if the person had not changed the reading before the search? With the time allowed, the reading names the rule by itself."""
        if not before["client"] or not JUDGES.search(question):
            return False
        result = self._result(read, access.of(account))
        return bool(result and result.rows and not (search.timed(self.parts[read["part"]]) and any(key in search.TIMES for key, _, _ in result.columns)))

    def rule_question(self, question):
        """The question about our rules that must be answered first, without anything about the client."""
        text = f"""A member of staff of an investment company asks: "{question}"

To answer this, we first need the rule of our company. Write the one general question about our rules that we must look up. Name no client, date or amount."""

        def check(answer):
            asked = answer["question"].strip()
            if not asked:
                return "Write a question."
            return "Do not name a client." if re.search(r"\bFW\d", asked, re.I) or checking.words_of(asked) & self.naming.words() & checking.words_of(question) else ""
        return self.model.ask(text, form(question={"type": "string"}), check, 100)["question"].strip()

    def lines_to_judge(self, question, part, client, may):
        """{list: numbers of its records} of the same client. The model only chooses from the numbers of records that this person may see."""
        chosen = {}
        for key in LINES_TO_JUDGE:
            if key == part.key or not self.records.visible(key, may):
                continue
            rows = self.records.find(key, may, client_id=client)[-search.PAGE:]
            if not rows:
                continue
            own, *others = [one for one in self.records.fields.parts[key].fields.values() if one.key != "client_id"]
            lines = "\n".join(f"- {row[own.key]}: " + "; ".join(shown_text(row[one.key], one.kind) for one in others if row.get(one.key) is not None) for row in rows)
            text = f"""A member of staff of an investment company asks: "{question}"

These are records of the same client:
{lines}

records: the numbers of the records about the same subject as the question, or that say why another rule counts for this client. Leave it empty when no record does."""
            numbers = self.model.ask(text, form(records={"type": "array", "maxItems": 3, "items": choice(row[own.key] for row in rows)}), lambda answer: "" if set(answer["records"]) <= {row[own.key] for row in rows} else "Choose only from the numbers above.", 100)["records"]
            if numbers:
                chosen[key] = list(dict.fromkeys(numbers))
        return chosen

    def _result(self, read, may):
        try:
            plan = search.read(read["part"], read["raw"], self.records.fields)
            return None if plan.not_listed else search.run(plan, self.records, may, read["client"])
        except (Hidden, OnePersonAtATime, NotOpen):
            return None

    def _rows(self, read, may):
        result = self._result(read, may)
        return result.rows if result else []

    def _other_list_needed(self, read, may):
        """True when the plan looks for words, and this list has no field for them or no record with them, or when it does not cover the question. They may stand in another list."""
        filters = read["raw"]["filters"]
        if search.NOT_LISTED in [one["field"] for one in filters]:
            return True
        if read["raw"]["not_covered"]:
            return True
        return any(one["test"] == "contains" for one in filters) and not self._rows(read, may)

    def _check_pick(self, parts, others, question, asked):
        """With a question: when its words clearly name another list, the choice goes back once. asked: the same question, also when the list was chosen before.
        "Not held" goes back once when each main word is like a word of our lists. If the model says it again, it counts."""
        said, not_held, names = [], [], self._names_of_people()

        def check(answer):
            if answer["about"] not in parts and answer["about"] not in others:
                return "Choose one of the lists."
            if question and not said and answer["about"] in self.own and (better := plan_check.better_list(question, answer["about"], self.lists(question), self.naming.words())) in parts:
                said.append(better)
                return f'The words of the question fit the list "{better}" better. Choose the list whose records are asked for.'
            if answer["about"] in SOURCES or not_held:
                return ""
            for one in answer["things"]:
                if self._asks_for_nothing_of_ours(one, asked, answer["name"]):
                    known = [text for own, of_fields in self.lists(asked).values() for text in [*own, *of_fields]]
                    if all(plan_check._any_alike(word, known) for word in coverage.main_words(one["words"], names)):
                        not_held.append(one["words"])
                        return f'You chose "{NOT_HELD}" for "{one["words"]}". Look at the list once more. If an entry holds it, choose that entry. If none does, choose "{NOT_HELD}" again.'
            return ""
        return check

    def pick_text(self, question, parts, others):
        held = []
        for entry, words in self.entries(parts).items():  # one line for each list, so that its name stands there once
            about = f"{entry.partition(': ')[2] or entry} ({', '.join(words)})"
            held = [*held, f"- {about}: "] if entry in parts else [*held[:-1], held[-1] + ("; " if held[-1][-2:] != ": " else "") + about]
        lines = [f"- {name}: {about}" for name, about in others.items()]
        return f"""You help the staff of an investment company to find something in their records. This is everything that the records hold: each list, and after it the details in it, with other words for them in brackets:
{chr(10).join(held)}
- {NOT_HELD}: anything else

What is not in the records:
{chr(10).join(lines)}

A member of staff asks: "{question}"

things: each thing that the question asks about, also in a condition. words: copied from the question. entry: the one detail above that holds exactly this, written as list and detail, such as "{next(entry for entry in self.entries(parts) if ': ' in entry)}", or only the list. An entry that is only similar does not hold it: then choose "{NOT_HELD}". Leave out the name of a client.
about: the one list that holds the answer. Choose the list whose records are asked for, or counted.
name: the name of the client, person or company in the question, copied word for word. Leave it empty when no one is named."""

    def _fields(self, part):
        return [*part.fields.values(), *computed.FIELDS.get(part.key, {}).values()]

    def plan(self, question, part, client_id, may, entries=()):
        """entries: what the question asks for, as chosen from the list of what we hold."""
        known = self._fields_for(part, client_id, question)
        names = [*known, search.NOT_LISTED]
        fields = form(meaning={"type": "string"},
                      filters={"type": "array", "maxItems": 5, "items": form(field=choice(names), test=choice(search.TESTS), value={"type": "string"})},
                      do=choice(search.ACTIONS), of=choice(["", *names]), show={"type": "array", "maxItems": 6, "items": choice(names)})

        said, uncovered, last = [], [], {}

        def not_covered(answer):
            """The words that nothing in the plan is about. A question that needs a rule of the company, or wants everything, asks for more than one plan can hold."""
            return [] if JUDGES.search(question) or BROAD.search(question) else self._not_covered(question, part, client_id, may, answer, known)

        def check(answer):
            last.clear()
            last.update(answer)
            answer["not_covered"] = []
            if problem := plan_check.unclear(question, answer["filters"], lambda name: known[name][0].kind if name in known else None):
                return problem  # still unclear at the end: the person is asked to say it in another way
            before = [dict(one) for one in answer["filters"]]
            answer["filters"] = self._second_look(question, answer["filters"], known, client_id)
            answer["corrected"] = [] if before == answer["filters"] else before  # kept with the question, so that the record shows what the code corrected
            try:
                plan = search.read(part.name, answer | {"client": ""}, self.records.fields)
            except search.BadPlan as error:
                return str(error)
            missing = not_covered(answer)
            if plan.not_listed:
                if missing or "" in uncovered or search.NOT_LISTED not in answer["show"] or JUDGES.search(question) or BROAD.search(question):
                    answer["all_covered"] = not missing and "" in uncovered
                    return None
                uncovered.append("")
                return f'The rest of your answer holds every word of the question. Choose "{search.NOT_LISTED}" only when the question asks to show something else.'
            answer["not_covered"] = missing
            if said or uncovered:
                return None
            if missing:
                uncovered.extend(missing)
                said.append(f'Nothing in your answer is about "{", ".join(missing)}". Use the field that holds exactly this. If no field holds it, choose "{search.NOT_LISTED}" under show.')
            unknown = search.unknown_value(plan, self.records, may)
            said.extend([f"{unknown} If the question does not ask for exactly this, leave this condition out."] if unknown else [])
            said.extend(plan_check.problems(question, answer["filters"], {name: found[0] for name, found in known.items()}, self.lists(question), self.naming.words()))
            return f"{' '.join(said)} If your answer was right, give it again." if said else None
        try:
            answer = self.model.ask(self.plan_text(question, part, client_id, known, entries), fields, check)
        except NoUsableAnswer:
            raise NoPlan(last) from None
        if answer.get("all_covered") and answer["do"] in ("List", "Count") and search.NOT_LISTED in answer["show"] and search.NOT_LISTED not in [one["field"] for one in answer["filters"]]:
            named = [one.name for one in part.fields.values() if one.key in NAMES and one.name in known]
            answer |= {"of": "", "show": list(dict.fromkeys([*named, *(one["field"] for one in answer["filters"])]))}  # every word is covered, so nothing is missing: the names, and the fields of the conditions (section 7, rule 4)
        return {key: answer[key] for key in ("filters", "do", "of", "show", "corrected", "not_covered")} | {"client": ""}

    def _not_covered(self, question, part, client_id, may, answer, known):
        every = self.records.fields.everything()

        def used(name, value=None):
            field, other = known[name]
            return field, every.get(other), value
        plan = {"filters": [used(one["field"], str(one["value"])) for one in answer["filters"] if one["field"] in known], "show": [used(name) for name in [*answer["show"], answer["of"]] if name in known]}
        missing = coverage.not_covered(question, plan, part, self._words_of_client(client_id), self._names_of_people())
        if missing and any(one["test"] == "contains" for one in answer["filters"]):  # what was said about "an old pension" may also hold the word "moving"
            result = self._result({"part": part.name, "raw": answer | {"client": ""}, "client": client_id}, may)
            keys = {one["field"]: known[one["field"]][0].key for one in answer["filters"] if one["test"] == "contains" and one["field"] in known and not known[one["field"]][1]}
            there = {word for row in (result.rows if result else ()) for key in keys.values() for word in plan_check.words_of(row.get(key) or "")}
            missing = [word for word in missing if not any(coverage.same(word, other) for other in there)]
        return missing

    def _second_look(self, question, filters, known, client_id):
        """What plan_check.py puts right. The line "How I read your question" shows the plan after this."""
        filters = coverage.with_countries(filters, lambda name: known[name][0] if name in known else None)
        filters = plan_check.comparisons(question, filters, lambda name: known[name][0].kind if name in known else None)
        if client_id:
            filters = plan_check.without_the_client(filters, lambda words: self.naming.is_client(words, client_id))
        return plan_check.either(question, filters)

    def _fields_for(self, part, client_id, question):
        """The fields that the model can choose from. When the client is known, the app itself keeps to that client."""
        near = {"", "clients", *(one.key for one in self.near(question))}
        known = {name: found for name, found in search.names(self.records.fields, part).items() if found[1] in near}
        if client_id:
            known = {name: found for name, found in known.items() if name not in ("Client ID", "Client name", "Main contact") and found[1] != "clients"}
        return known

    def _words_of_client(self, client_id):
        client = next((row for row in self.records._all("clients") if row["client_id"] == client_id), {})
        return plan_check.words_of(client.get("client_name", ""))

    def plan_text(self, question, part, client_id, known, entries=()):
        lines, first = [], {}
        for name, (one, of) in known.items():
            kind = {"text": "words", "money": "number"}.get(one.kind, one.kind)
            about = f"one of: {', '.join(one.choices)}" if one.choices else kind
            lines.append(f"- {name} ({about})" + (f". Also called: {', '.join(one.words)}" if not of else ""))
            if of in self.records.fields.others:
                first.setdefault(of, name)
        lines += [f'- To find only clients with a record in the list "{self.records.fields.others[of].name}", use "{name}" with the test "is not empty"' for of, name in first.items()]
        asked = [name for entry in entries for name in known if name in (entry.removeprefix(f"{part.name}: "), entry, search.OF_CLIENT + entry.removeprefix("Client: "))]
        chosen = f"\nIt asks about these fields: {', '.join(dict.fromkeys(asked))}" if asked else ""
        whose = " The app already searches only the records of the client in the question, so do not add a filter for the name." if client_id else ""
        return f"""Today is {TODAY:%A} {day(TODAY.isoformat())}. You turn a question into a search in the list "{part.name}" of an investment company.{whose}

The fields of this list:
{chr(10).join(lines)}
- {search.NOT_LISTED}: when the question asks for a detail that no field above holds

The question: "{question}"{chosen}

Fill in:
meaning: in one short sentence, what is asked.
filters: one for each condition in the question, and none when everything is asked for. Write a day as 2026-03-15, a whole month as 2026-03 and a whole year as 2026. For a whole month or year, use the test "is". Use "is empty" for something that has not happened or is not filled in. Do not add a condition that is not in the question.
do: "List" to show records, "Count" for how many, "Add up" for a total amount, "Average", "Highest" for the most, longest, newest or last, "Lowest" for the least, shortest, oldest or first.
of: the field to add up, or to compare. Leave it empty for "List" and "Count".
show: the fields that the question asks for. Leave it empty when no special field is asked for."""

    # Step 4: search with the access of this person. Also used when an earlier answer is opened again

    def refused(self, read, account):
        """The fixed message for this reading, or nothing when it can be searched. No record is shown or counted here."""
        may = access.of(account)
        if uses_aml(read) and not may.aml:
            return Answer(say("aml_not_shown"))
        if read["source"] in FIXED:
            return Answer(say(FIXED[read["source"]]))
        if read["source"] == "documents":
            return None
        part = self.parts.get(read.get("part"))
        if "A" not in may.groups and (not part or "client_id" in part.fields):
            return Answer(say("no_client_access"))
        if read["source"] == "which":
            if may.one_at_a_time:
                return Answer(say("one_client"))
            return Answer(say("which_client"), clients=[row for client, _ in self.named(read["name"]) or [] for row in self.records.find("clients", may, client_id=client)])
        if may.one_at_a_time and not read["client"] and "client_id" in part.fields:
            return Answer(say("one_client"))
        if not read["raw"]:
            return Answer(say("not_understood"))
        try:
            plan = self._plan_of(read)
            search.allowed(plan, self.records, may)
        except Hidden:
            return Answer(say("nothing_found"))
        if not self.records.visible(part.key, may):
            return Answer(say("nothing_found"))
        if read["source"] == "build":
            return Answer(say("build_it_here"), reading=search.reading(plan, self.records, may, read["client"]))
        return None

    def reading(self, read, account):
        """The line "How I read your question" of a reading that was not refused, before the search."""
        if read["source"] == "documents":
            return f"{DOCUMENTS}."
        return search.reading(self._plan_of(read), self.records, access.of(account), read["client"])

    def find(self, read, account):
        if refused := self.refused(read, account):
            return refused
        if read["source"] == "documents":
            return self._from_documents(read["question"], account)
        may = access.of(account)
        answer = self._from_records(read, may)
        for key, numbers in (read.get("also") or {}).items():
            self._add(answer, key, numbers, read["client"], may)
        if read.get("rule") and answer.result:
            try:
                answer.rule = self.rule(read["rule"], account)
            except NotOpen as error:
                answer.left_out.append(say(NOT_OPEN[error.tool]))
        return answer

    def _from_documents(self, question, account):
        try:
            rule = self.rule(question, account)
        except NotOpen as error:
            return Answer(say(NOT_OPEN[error.tool]))
        return Answer(rule["text"], rule=rule)

    def rule(self, question, account):
        """The company assistant uses the same AI model, so it waits its turn."""
        with self.model.one_at_a_time:
            return self.records.others.document_answer(question, account["team"])

    def _plan_of(self, read):
        plan = search.read(read["part"], read["raw"], self.records.fields)
        if read["person"] and plan.part.key == "papers" and sum(row["client_id"] == read["client"] for row in self.records._all("people")) > 1:  # not the passport of the other one. A paper of nobody stays
            whose = plan.part.fields["person_id"]
            plan.filters += [search.Filter("Person ID", whose, "", "is", read["person"]), search.Filter("Person ID", whose, "", "is empty", None, True)]
        if read["person"] and plan.part.key == "people":
            plan.filters.append(search.Filter("Person ID", plan.part.fields["person_id"], "", "is", read["person"]))
        if read.get("yes_or_no") and not plan.show and not plan.not_listed and plan.do in ("List", "Count"):  # the answer shows no other detail of the person
            named = [one for one in plan.part.fields.values() if one.key in NAMES]
            plan.show = [(one.name, one, "") for one in named] + [(one.name, one.field, one.of) for one in plan.filters if one.field.key not in (*NAMES, "person_id")]
        return plan

    def _from_records(self, read, may):
        plan, left_out = self._plan_of(read), []
        while True:
            try:
                result = search.run(plan, self.records, may, read["client"])
                break
            except (Hidden, OnePersonAtATime):
                return Answer(say("nothing_found"))
            except NotOpen as error:  # the answer comes from the rest, and names the source that is missing
                left_out.append(say(NOT_OPEN.get(error.tool, "source_not_open")))
                if plan.part.key == error.tool or plan.of and plan.of[2] == error.tool:
                    return Answer(left_out[0])
                plan.filters, plan.show = [one for one in plan.filters if one.of != error.tool], [one for one in plan.show if one[2] != error.tool]
        if read.get("yes_or_no") and not plan.not_listed and not result.rows and (other := self._what_it_says(plan, read, may)):
            return other
        if plan.not_listed or self._closed_kind(plan, may):
            return Answer(say("nothing_found"), left_out=left_out)
        if message := self._not_started(plan, may, result):
            return Answer(message, left_out=left_out, reading=result.reading)
        if not result.rows:
            return Answer(say("no_record_fits"), left_out=left_out, reading=result.reading)
        if read.get("rule_left_out"):
            left_out.append(say("rule_not_looked_up"))
        total = self._total(plan, result) if read.get("total") else ""
        return Answer(" ".join(filter(None, (self.fixed_sentence(result), total))), result, left_out=left_out, total=total)

    def _closed_kind(self, plan, may):
        """Does the search ask for a kind of paper that this person may not open? We may hold it, so "No record fits" would be false. It does not look at the records, so the message gives nothing away."""
        kinds = self.records.fields.paper_groups
        return any("papers" in (one.of, plan.part.key if not one.of else "") and one.field.key == "type" and one.test == "is" and any(one.value in names and group not in may.groups for group, names in kinds.items()) for one in plan.filters)

    def _not_started(self, plan, may, result):
        """The message when the search needs a list that another tool has not begun (section 7, "A source that has not worked yet"). Nothing otherwise."""
        needed = {}  # {list: keys of its fields that the search needs}
        shown = [(one, of) for _, one, of in plan.show] if result.nothing_recorded or not result.rows else []
        for one, of in [*((one.field, one.of) for one in plan.filters), *([plan.of[1:]] if plan.of else []), *shown]:
            needed.setdefault(of or plan.part.key, set()).add(one.key)
        needed.setdefault(plan.part.key, set())
        others = self.records.others
        return next(filter(None, (others.not_started(part, keys, may, not result.rows) for part, keys in needed.items() if part in self.records.fields.others)), "")

    @staticmethod
    def _total(plan, result):
        """The total of each kind of amount, when the question asks how much and the rows hold two or more. The model never adds."""
        if result.do != "List":
            return ""
        asked = [(name, one) for name, one, of in plan.show if one.kind == "money" and not of] or [(one.name, one) for one in plan.part.fields.values() if one.kind == "money" and one.key in [key for key, _, _ in result.columns]]
        amounts = [(name, [row[one.key] for row in result.rows if row.get(one.key) is not None]) for name, one in asked]
        return " ".join(say("total_of_rows", field=name, total=shown_text(sum(values), "money")) for name, values in amounts if len(values) > 1)

    def _person_in(self, question, client):
        """The one linked person of this client whose whole name is in the question. "Anna Bell" also fits the client "Tom and Anna Bell", and then the answer must not be about Tom."""
        if OTHERS_TOO.search(question):
            return None
        asked = set(plan_check.words_of(question))
        named = [row["person_id"] for row in self.records._all("people") if row["client_id"] == client and set(plan_check.words_of(row["full_name"])) <= asked]
        return named[0] if len(named) == 1 else None

    def _what_it_says(self, plan, read, may):
        """For "Is Anna a trustee?", when no record fits: the role that the one record of Anna has. "No" only for a field with fixed choices, because other words can mean the same."""
        about = [one for one in plan.filters if one.field.key not in (*NAMES, "person_id")]
        if len(about) != 1 or about[0].of or about[0].test not in ("is", "contains") or about[0].field.kind not in ("choice", "text"):
            return None
        one = about[0]
        try:
            result = search.run(search.Plan(plan.part, [other for other in plan.filters if other is not one], plan.show), self.records, may, read["client"])
        except (Hidden, OnePersonAtATime, NotOpen):
            return None
        if len(result.rows) != 1 or not (value := result.rows[0].get(one.field.key)):
            return None
        if set(plan_check.words_of(one.value)) <= set(plan_check.words_of(value)):  # "Owner" in "Director and owner"
            return Answer(self.fixed_sentence(result), result)
        row = result.rows[0]
        who = next((row[key] for key in NAMES if row.get(key)), row[result.own_id])
        return Answer(say("no_but_recorded" if one.field.kind == "choice" else "only_recorded", who=who, field=one.field.name, value=value), result, final=True)

    def _add(self, answer, key, numbers, client, may):
        """Adds records of another list that belong to the answer. numbers: which ones, or nothing for all of this client."""
        part = self.records.fields.everything()[key]
        try:
            result = search.run(search.Plan(part), self.records, may, client)
        except (Hidden, OnePersonAtATime):
            return
        except NotOpen as error:
            answer.left_out.append(say(NOT_OPEN.get(error.tool, "source_not_open")))
            return
        result.rows = [row for row in result.rows if numbers is None or row[result.own_id] in numbers]
        if result.rows and answer.result:
            answer.more.append(result)
        elif result.rows:
            answer.text, answer.result = self.fixed_sentence(result), result

    def fixed_sentence(self, result):
        if result.nothing_recorded:
            return say("not_recorded", names=", ".join(result.nothing_recorded))
        if result.do == "List":
            count = len(result.rows)
            name = result.part.name.lower() if count == 1 else search.plural(result.part.name).lower()
            return f"I found {count} {name}."
        what = {"Count": "The number", "Add up": "The total", "Average": "The average", "Highest": "The highest", "Lowest": "The lowest"}[result.do]
        of = f" ({result.of.name})" if result.of else ""
        return f"{what}{of} is {shown_text(result.number, result.of.kind if result.of else 'number')}."

    # Step 5: the sentences

    def sentence(self, question, answer):
        """The model's own sentences when they pass the check, and otherwise nothing."""
        result = answer.result
        if result.nothing_recorded or len(result.rows) > search.PAGE and not self._must_say(result):
            return ""  # a long list needs no sentences
        found = self._found(answer)
        judge = " Say first if it was right or not, and then why, with the rule." if answer.rule else ""
        text = f"""A member of staff of an investment company asked: "{question}"

{found}

Answer the question in one to three short sentences, in plain English.{judge} Use only what is written above. Copy each name, date and number exactly. Do not add advice or anything else."""
        try:
            reply = self.model.ask(text, form(answer={"type": "string"}), lambda reply: "" if reply["answer"].strip() else "The answer is empty.", 200)["answer"].strip()
        except NoUsableAnswer:
            return ""
        return reply if self.still_fits(reply, answer) else ""

    def still_fits(self, text, answer):
        """Compares the sentences with the rows and the rule. Also used when an earlier answer is opened again."""
        result = answer.result
        counted = f"{len(result.rows)} records, {len({row['client_id'] for row in result.rows if row.get('client_id')})} clients"
        return checking.fits(text, f"{self._found(answer)}\n{counted}", self._must_say(result), self.naming.words())

    def _must_say(self, result):
        """The number that the code worked out. The answer must hold it."""
        return result.number if result.do in ("Count", "Add up", "Average") else None

    def _found(self, answer):
        """What the model gets to read, as plain text. A long list is left out, because then only the number counts."""
        lines = []
        for result in answer.results():
            rows = [self._row_text(row, result.columns) for row in result.rows] if len(result.rows) <= search.PAGE else []
            lines += [f"The search: {result.reading} {result.notes}", f"The result: {self.fixed_sentence(result)}", *rows]
        lines += [answer.total] if answer.total else []
        if answer.rule:
            lines.append(f"What our company documents say: {answer.rule['text']}")
        return "\n".join(lines)

    def _row_text(self, row, columns):
        return "- " + "; ".join(f"{name}: {shown_text(row[key], kind)}" for key, name, kind in columns)

    # All steps together

    def ask(self, question, account, client_id=None, page=None, earlier=()):
        """Gives what was understood, the answer, and the seconds it took. ModelStopped goes on to the page.
        client_id: the client that the person chose. page: the client whose page is open. earlier: the last questions of this person."""
        start = time.monotonic()
        with self.model.a_person_waits():
            question, read = self.read(question, account, client_id, page, earlier)
            read, answer = self.answer(question, read, account)
        return read, answer, round(time.monotonic() - start, 1)

    def read(self, question, account, client_id=None, page=None, earlier=()):
        """Gives the question in full, and what was understood."""
        with self.model.a_person_waits():
            whole = self.whole_question(question, earlier, page) if not client_id and not about_aml(question) else None
            question = whole or question
            listed = spreadsheet.asked_for(question)  # the same question, without the words about the file
            question = listed or question
            return question, self.understand(question, account, client_id or self.subject(question, page)) | ({"asked_as": whole} if whole else {}) | ({"spreadsheet": True} if listed else {})

    def answer(self, question, read, account, sentences_can_wait=False):
        """After "Search": what else the answer needs, the search, and the sentences of the model. sentences_can_wait: when the model stopped, the rows and a fixed sentence are enough."""
        if read["source"] == "records" and read["raw"] and not self.refused(read, account):
            try:
                read = read | self._also(question, read, access.of(account))
            except NoUsableAnswer:
                read = {"source": "not understood"}
        answer = self.find(read, account)
        if answer.result and not answer.final:
            try:
                with self.model.a_person_waits():
                    said = self.sentence(question, answer)
            except ModelStopped:
                if not sentences_can_wait:
                    raise
                said = ""
            answer.text = " ".join(filter(None, (said, answer.total))) if said else answer.text
        return read, answer


class Asked:
    """The questions that were asked, each with its plan and its seconds. The answer itself is never kept."""
    def __init__(self, database):
        self.database = database
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS asked (id INTEGER PRIMARY KEY, who TEXT, asked_at TEXT, question TEXT, plan TEXT, seconds REAL)")

    def add(self, who, asked_at, question, read, seconds):
        with self.database.change() as db:
            return db.execute("INSERT INTO asked (who, asked_at, question, plan, seconds) VALUES (?, ?, ?, ?, ?)",
                              (who, asked_at, question, json.dumps(read, ensure_ascii=False), seconds)).lastrowid

    def searched(self, number, read, seconds):
        """The person pressed "Search". False when that was done before. seconds: added to those of the reading."""
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT plan FROM asked WHERE id = ?", (number,)).fetchone()
            if not json.loads(row["plan"]).get("waits"):
                return False
            db.execute("UPDATE asked SET plan = ?, seconds = seconds + ? WHERE id = ?", (json.dumps(read, ensure_ascii=False), seconds, number))
            return True

    def last(self, who, count=3):
        """The last questions of this person in full, the oldest first."""
        with self.database.change() as db:
            rows = db.execute("SELECT question, plan FROM asked WHERE who = ? ORDER BY id DESC LIMIT ?", (who, count)).fetchall()
        return [json.loads(row["plan"]).get("asked_as") or row["question"] for row in reversed(rows)]

    def get(self, number, who):
        """The question and its plan, only for the person who asked it."""
        with self.database.change() as db:
            row = db.execute("SELECT * FROM asked WHERE id = ? AND who = ?", (number, who)).fetchone()
        return dict(row) | {"plan": json.loads(row["plan"])} if row else None
