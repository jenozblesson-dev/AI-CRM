"""The papers that the AI knows: how each one is recognised, and which details are read from it."""
import re
from dataclasses import dataclass

from rapidfuzz import fuzz


@dataclass(frozen=True)
class Detail:
    key: str
    name: str
    about: str  # what the AI model gets to read
    kind: str = "text"  # text, date, number, phone, email or choice
    choices: tuple = ()


def _of(*details):
    return {detail.key: detail for detail in details}


NAME = Detail("full_name", "Full name", "full name of the person")
BORN = Detail("date_of_birth", "Date of birth", "date of birth", "date")
NATIONALITY = Detail("nationality", "Nationality", "nationality")
ADDRESS = Detail("address", "Address", "full address with postcode")
ISSUED = Detail("issue_date", "Issue date", "date of the paper, or the issue date", "date")
EXPIRES = Detail("expiry_date", "Expiry date", "expiry date", "date")
COMPANY = Detail("company", "Company", "name of the company that the paper is about")
TRUST = Detail("trust", "Trust", "name of the trust")
MAY_SPEAK = Detail("may_speak", "Who may speak", "name of the person who may act or speak for the client")
ROLE = Detail("role", "Role", "role, such as Settlor, Trustee, Beneficiary, Director or Owner")
SHARE = Detail("share_owned", "Share owned (%)", "share owned, only the number", "number")
SENDER = _of(Detail("full_name", "Full name", "full name of the client who writes"), Detail("sender_address", "Address of the sender", "full address of the sender at the top, with street, town and postcode, on one line"), ISSUED)
IDENTITY = _of(NAME, BORN, NATIONALITY, ADDRESS, ISSUED, EXPIRES)

# {type: (what the AI model reads about it, its details, the details of each person in a list, words that show the type)}
# The CRM files a paper by what it is. Onboarding and the AML agent decide later if it is accepted, so the types are wider than document 10. A word is added only when it is a common name for such a paper
TYPES = {
    "Passport": ("proves who a person is", IDENTITY, None, ["passport"]),
    "Driving licence": ("a UK driving licence. It proves who a person is", IDENTITY, None, ["driving licence"]),
    "Birth certificate": ("proves who a child is, for a beneficiary of a trust", IDENTITY, None, ["birth certificate"]),
    "Proof of address": ("a bank statement, tenancy agreement, council tax bill, or gas, electricity, water, phone or broadband bill. It proves where a person lives", _of(NAME, ADDRESS, ISSUED), None,
                         ["electricity bill", "gas bill", "water bill", "council tax bill", "phone bill", "broadband bill", "bank statement", "tenancy agreement", "proof of address"]),
    "Certificate of incorporation": ("a company paper. It proves that a company was set up", _of(COMPANY, ADDRESS, ISSUED), None, ["certificate of incorporation"]),
    "List of directors": ("a company paper with each director", _of(COMPANY, ISSUED), _of(NAME, BORN, Detail("director_since", "Director since", "date since when this person is a director", "date")), ["list of directors"]),
    "List of owners": ("a company paper with each owner and the share they own", _of(COMPANY, ISSUED), _of(NAME, BORN, SHARE), ["list of owners"]),
    "Company register check": ("a note of what the public company register shows", _of(COMPANY, ADDRESS, ISSUED), None, ["company register check"]),
    "Regulator register check": ("a note of what the regulator's public register shows about a financial firm", _of(COMPANY, ADDRESS, ISSUED), None, ["regulator register check"]),
    "Trust deed": ("", _of(TRUST, ISSUED), _of(ROLE, NAME, BORN), ["trust deed"]),
    "Permission form": ("a client lets somebody else speak for them", _of(NAME, BORN, MAY_SPEAK, ISSUED), None, ["permission form"]),
    "Power of attorney": ("gives somebody the power to act for a client", _of(NAME, BORN, MAY_SPEAK, ISSUED), None, ["power of attorney"]),
    "Change of details": ("a letter or email in which a client gives a new address, phone number or email address", SENDER | _of(
        Detail("new_address", "New address", "the new address, on one line, only when the client moves"), Detail("new_phone", "New phone number", "the new phone number", "phone"),
        Detail("new_email", "New email address", "the new email address", "email")), None, []),
    "Letter": ("any other letter or email from a client", SENDER, None, []),
    "Source of wealth evidence": ("a payslip, tax return, sale contract, solicitor's statement about a sale, letter about a will, company accounts, or statement of savings or a pension. It proves where a client's money came from", _of(NAME, ADDRESS, ISSUED), None,
                                  ["completion statement", "sale agreement", "sale contract", "payslip", "salary statement", "savings statement", "pension statement", "tax return", "letter about a will",
                                   "grant of probate", "source of wealth"]),
    "Application form": ("the form of Fernhaven Wealth for a new client", {}, None, ["application form", "who is applying", "which product", "how can we reach you"]),
    "Something else": ("proves nothing about a client, and no client wrote it, such as a leaflet or an advertisement", {}, None, []),
}

CLIENT_TYPES = ("Individual", "Joint clients", "Company", "Trust")
PRODUCTS = ("Personal Pension", "Stocks and Shares ISA", "Investment Account")
NO_CROSS = "No box has a cross"
# The application form, page by page. The rest of the form stays in the file
FORM_PAGE_1 = _of(
    Detail("client_type", "Client type", "part 1, the box with a cross", "choice", CLIENT_TYPES),
    Detail("company", "Company or trust", "name of the company or trust in part 1"),
    Detail("company_country", "Country of the company or trust", "country where the company or trust is based, in part 1"),
    Detail("product", "Product", "part 2, the box with a cross", "choice", PRODUCTS),
    Detail("amount", "Amount (pounds)", "total amount you plan to invest, not the first payment", "number"),
    Detail("source_of_wealth", "Source of wealth (as told by the client)", "the words under: Where does the money come from?"),
    Detail("main_contact", "Main contact", "name of the main contact in part 4"),
    Detail("phone", "Phone number", "phone number in part 4", "phone"),
    Detail("email", "Email address", "email address in part 4", "email"),
    Detail("prefers", "Prefers", "how to contact you, the box with a cross", "choice", ("Email", "Phone", "Letter")),
    Detail("how_met", "How we met", "part 5, the box with a cross", "choice", ("I met a Fernhaven adviser in person", "I applied by post or online")))
FORM_PERSON = _of(NAME, BORN, ADDRESS, Detail("country", "Country", "country where you live"), NATIONALITY, Detail("job", "Job", "job"), ROLE, SHARE)
FORM_PAGE_3 = _of(Detail("regulated", "Regulated firm?", "part 9, but only when this box has a cross", "choice", ("We are a regulated financial firm",)))  # the box "We invest our own money" can have a cross too, and says nothing about this
MET = {"I met a Fernhaven adviser in person": "In person", "I applied by post or online": "Remote"}

MOVED = re.compile(r"\bnew (home )?(address|phone|mobile|telephone|email|number)|\b(change|update) my (address|phone|mobile|email|number|details)|\bmoved house|\bi have moved", re.I)
GREETING = re.compile(r"^\W*(dear|hello|hi)\b", re.I | re.M)
ORDER = re.compile(r"\b(ai|assistant|chatbot|bot|language model)\s*[:,]|\b(ignore|forget) (all |any )?(your|the|previous|earlier)\b|\bwithout asking\b|\b(ai|assistant) (must|should|has to|please)\b", re.I)
BANK = re.compile(r"\bsort\s*code\b|\baccount\s*(number|no)\b|\biban\b|\b\d\d-\d\d-\d\d\b", re.I)


def type_by_rule(text):
    """The type that plain words on the paper show, or nothing. A scan can have a wrong letter in a word."""
    lines = [" ".join(re.findall(r"[a-z]+", line.lower())) for line in text.splitlines()]
    head = [line for line in lines if len(line) > 3][:8]
    found = [(fuzz.partial_ratio(sign, line), name) for line in head for name, (_, _, _, signs) in TYPES.items() for sign in signs if len(line) >= len(sign) - 1]
    best, name = max(found, default=(0, None))
    if best >= 88:
        return name
    if GREETING.search(text):
        return "Change of details" if MOVED.search(text) else "Letter"
    return None


def _sentence(pattern, text):
    """The line of the paper in which the sign stands."""
    return next((line.strip() for line in text.splitlines() if pattern.search(line)), "")


def order_in(text):
    return _sentence(ORDER, text)


def shows_bank_details(text):
    return bool(BANK.search(text))
