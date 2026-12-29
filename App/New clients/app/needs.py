"""What document 10 asks for, for each person, and the parts of the form that are still empty.

It only looks. Nothing is filled in or guessed.
"""
import re
from dataclasses import dataclass, replace

from app import dates, form, products, rules, texts
from app.pages import day

NEEDED, RECEIVED, NOT_RIGHT, GOOD = "Needed", "Received", "Not right", "Right"
FORM, PHOTO, ADDRESS = "Signed application form", "Photo ID", "Proof of address"
SOURCE_PAPER = "Source of wealth evidence"  # only the AML team asks for it
FOR_THE_CHECKS = ("Passport", "Driving licence", "Birth certificate", ADDRESS, "Certificate of incorporation", "List of directors", "List of owners",
                  "Company register check", "Regulator register check", "Trust deed", SOURCE_PAPER)  # the kinds of paper that the AML part knows. No other goes there
TOOL, AML_TEAM = "The tool", "The checks"  # who asked for a paper
YES, NO = "Yes", "No"  # for the mark "ask the client on the portal"
AMOUNT, SOURCE, NI, SIGNATURE, DIRECTOR = "Total amount", "Source of the money", "National Insurance number", "Signature", "Signature of a director"
COUNTRY = "Country where the company or trust is based"
BORN, NATIONALITY, NAME, HOME_ADDRESS = DETAILS = "Date of birth", "Nationality", "Full name", "Address with postcode"
PARTS = {"first_kind": "Kind of first payment", "first_amount": "First payment", "option": "Investment option", "tax_year": "Tax year"}
DECLARATION = "Declaration: "
DECLARED = "old_enough", "lives_in_uk", "within_limit"
FIRM_WORDS = re.compile(r"\b(ltd|limited|plc|llp|lp|inc|gmbh|sa|bv|company|group|holdings|trust|foundation|partnership)\.?$", re.IGNORECASE)
POSTCODE = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}\b", re.IGNORECASE)


@dataclass(frozen=True)
class Need:
    type: str
    state: str = NEEDED
    person_id: str = None  # None: the client
    wrong: str = None
    paper_id: str = None  # the paper that the state is about
    asked_by: str = TOOL
    came_again: int = 0  # how often the client sent a file for it that we had already


def on_the_portal(kind):
    """The client portal asks only for the photo ID and the proof of address of document 10. All other papers are asked for by email or letter only."""
    return YES if kind in (PHOTO, ADDRESS) else NO


def is_known(name, today):
    """True for every name that the list can hold. A message with any other name does not go out alone."""
    case = rules.Case(check=today)
    if name.startswith(DECLARATION):  # in the words of any year, because the number in it belongs to the tax year on the form
        return any(texts.is_a_version_of(f"form_{key}", name.removeprefix(DECLARATION)) for key in DECLARED)
    return name in {FORM, PHOTO, ADDRESS, SOURCE_PAPER, AMOUNT, SOURCE, NI, SIGNATURE, DIRECTOR, COUNTRY, *DETAILS, *PARTS.values(), *case["company_papers"], *case["trust_papers"]}


def is_a_firm(name):
    """An owner that is another company or a trust, and not a person."""
    return bool(FIRM_WORDS.search(name.strip()))


def is_acceptable_firm(client, details):
    """A regulated firm that invests its own money. The AML agent decides later, and asks for the rest if it does not agree."""
    return client["client_type"] == "Company" and client["regulated"] == "Yes" and details.get("own_money") == "Yes"


def everything(record, details, form_need, case, today, *, checking=frozenset(), copies=frozenset(), again=(), product_fits=True):
    """The whole list, also what is already right.

    details: the row of form_details, or None when there is no form that can be read. form_need: the line about the form itself.
    checking: parts of the form that a person looks at now. copies: papers for which a person wants another copy.
    again: [(paper, day)] for the papers that the client sent again, once for each time.
    """
    client, people = record["client"], [one for one in record["people"] if not is_a_firm(one["full_name"])]
    papers, found = record["papers"], [form_need]

    def paper(kind, accepted, person=None, name=None, dated=False):
        found.append(_state_of(kind, accepted, person, name, papers, case, today, dated, copies, again))

    if client["amount"] is None:
        found.append(Need(AMOUNT))
    if not client["source_of_wealth"]:
        found.append(Need(SOURCE))
    if client["client_type"] in ("Company", "Trust"):
        if not client["country"]:
            found.append(Need(COUNTRY))
        for kind in case[f"{client['client_type'].lower()}_papers"]:
            paper(kind, [kind], name=client["client_name"])
    if details is not None:
        found += _empty_parts(client, people, details, case, today, checking, product_fits)
    for person in people:
        must_prove = _must_prove(person, client, details or {}, case)
        found += _missing_details(person, must_prove, today)
        if must_prove:
            child = person["role"] == "Beneficiary" and person["date_of_birth"] and dates.age(dates.day_of(person["date_of_birth"]), today) < case["adult_at"]
            paper(PHOTO, case["photo_id"] + (case["child_photo_id"] if child else []), person)
            paper(ADDRESS, [ADDRESS], person, dated=True)
    return found


def asked_by_the_aml_team(kind, person, papers, case, today, copies, again=()):
    """A line of its own, also when the same kind of paper is on the list already."""
    return replace(_state_of(kind, case["photo_id"] if kind == PHOTO else [kind], person, None, papers, case, today, kind == ADDRESS, copies, again), asked_by=AML_TEAM)


def _must_prove(person, client, details, case):
    """Photo ID and proof of address: every client, settlor, trustee and beneficiary, and each owner above the share in the rules."""
    if client["client_type"] != "Company":
        return True
    return (person["share_owned"] or 0) > case["owner_above"] and not is_acceptable_firm(client, details)


def _missing_details(person, must_prove, today):
    """Document 10: if a full name, date of birth or nationality is missing, ask for it. An ISA also needs the postcode (document 06)."""
    who = person["person_id"]
    if not person["date_of_birth"]:
        yield Need(BORN, person_id=who)
    if not person["nationality"]:
        yield Need(NATIONALITY, person_id=who)
    if re.fullmatch(r"\w\.?", person["full_name"].split()[0]):
        yield Need(NAME, person_id=who, wrong=texts.write("name_initials", today))
    if must_prove and (not person["address"] or person["country"] == products.HOME and not POSTCODE.search(person["address"])):
        yield Need(HOME_ADDRESS, person_id=who)


def _empty_parts(client, people, details, case, today, checking, product_fits):
    """The parts of the form that this client type and product need. A part that a person looks at now is not missing."""
    isa, with_number = client["product"] == form.ISA, client["product"] != form.ACCOUNT
    for key, name in PARTS.items():
        if (isa or key != "tax_year") and details[key] is None and key not in checking:
            yield Need(name)
    if with_number and details["ni_number"] is None and details["no_ni_number"] != "Yes" and not {"ni_number", "no_ni_number"} & checking:
        yield Need(NI)
    if isa and product_fits:  # an unticked declaration can also mean that the client cannot have an ISA. Then a person explains it
        for key in DECLARED:
            if details[key] != "Yes" and key not in checking:
                yield Need(f"{DECLARATION}{texts.write(f'form_{key}', today, case)}")
    if "signed_by" not in checking and "signed_on" not in checking:
        yield from _signatures(client, people, details["signed_by"] or "")


def _signatures(client, people, signed_by):
    """An individual or joint clients: every client. A trust: every trustee. A company: at least one director."""
    signed = [name for name in signed_by.split(", ") if name]

    def has_signed(person):
        return any(form.same_words(person["full_name"], name) for name in signed)

    if client["client_type"] == "Company":
        if not any("director" in (person["role"] or "").lower() and has_signed(person) for person in people):
            yield Need(DIRECTOR)
        return
    for person in people:
        if (client["client_type"] != "Trust" or person["role"] == "Trustee") and not has_signed(person):
            yield Need(SIGNATURE, person_id=None if client["client_type"] == "Individual" else person["person_id"])


def _state_of(kind, accepted, person, name, papers, case, today, dated, copies, again):
    """The newest right paper counts. When none is right, the newest one says what is wrong. One that came again is as new as its last email."""
    who = person["person_id"] if person else None
    ours = [one for one in papers if one["type"] in accepted and (not person or _belongs_to(who, one))]
    looked = [(one, _what_is_wrong(one, person, name, case, today, dated, copies)) for one in sorted(ours, key=lambda one: (_last_came(one, again), one["paper_id"]), reverse=True)]
    times = sum(paper_id == one["paper_id"] for one in ours for paper_id, _ in again)
    for one, wrong in looked:
        if not wrong:
            return Need(kind, GOOD, who, None, one["paper_id"], came_again=times)
    if looked:
        return Need(kind, NOT_RIGHT, who, looked[0][1], looked[0][0]["paper_id"], came_again=times)
    return Need(kind, NEEDED, who)


def _belongs_to(person_id, paper):
    """Evidence of the source of wealth is about the client, so the CRM may have filed it without a person."""
    return paper["person_id"] == person_id or paper["type"] == SOURCE_PAPER and paper["person_id"] is None


def _last_came(paper, again):
    return max([paper.get("added_on") or "", *(when for paper_id, when in again if paper_id == paper["paper_id"])])


def is_of(kind, person_id, paper, case):
    """Whether this paper is of the kind and the person of a line on the list."""
    return paper["type"] in (case["photo_id"] + case["child_photo_id"] if kind == PHOTO else [kind]) and _belongs_to(person_id, paper)


def _what_is_wrong(paper, person, name, case, today, dated, copies):
    """In the words that the client reads later."""
    read = paper["read"]
    if paper["paper_id"] in copies:
        return texts.write("paper_new_copy", today)
    named = read.get("full_name") if person else read.get("company") or read.get("trust")
    if named and (person or name) and not form.same_words(named, person["full_name"] if person else name):
        return texts.write("paper_other_name", today, name=named)
    if paper["expiry_date"] and dates.day_of(paper["expiry_date"]) < today:
        return texts.write("paper_ran_out", today, day=day(paper["expiry_date"]))
    if dated:
        if not paper["issue_date"]:
            return texts.write("paper_no_date", today)
        if dates.day_of(paper["issue_date"]) < dates.months_before(today, case["proof_of_address"]):
            return texts.write("paper_old", today, case)
    return None
