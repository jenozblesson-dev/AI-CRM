"""The product rules of documents 05, 06 and 09. They only say what a rule finds. What happens next is for a person."""
import re
from dataclasses import dataclass

from app import dates, rules, texts

HOME = "United Kingdom"
RULES_OF = {"Personal Pension": "pension", "Stocks and Shares ISA": "isa", "Investment Account": "account"}  # how the names of their rules begin
SINGLE, MONTHLY, TRANSFER = "Single payment", "Monthly payment", "Transfer from another provider"


@dataclass(frozen=True)
class Problem:
    code: str
    words: str
    a_person_may_allow: bool = False
    choice: str = ""  # what the client can do, for the message that New Business sends
    document: str = ""
    about_the_payment: bool = False

    @property
    def for_client(self):
        return re.sub(r" \(document \d+\)(?=\.).*", "", self.words) + "."


def problems(client, people, details, case, today):
    """details: the row of form_details, or {} while the form is not read. A value that is not known yet breaks no rule: it is asked for."""
    product, found = RULES_OF[client["product"]], []

    def add(code, text, rule, choice="", a_person_may_allow=False, ask_first="", **values):
        document = rules.document(rule)
        words = texts.write(text, today, case, product=client["product"], document=document, **values)
        found.append(Problem(f"product:{code}", words + (f" {texts.write(ask_first, today)}" if ask_first else ""), a_person_may_allow, texts.write(choice, today, **values) if choice else "", document, code.partition(":")[0] in ("least", "most")))

    holders = f"{product}_holders"
    if client["client_type"] not in case[holders]:
        add("type", "product_type", holders, who=_who(client["client_type"]))
        return found
    if product != "account" and people:
        _person_rules(product, people[0], details, case, today, add)
    _payment_rules(product, details, case, today, add)
    return found


def _who(client_type):
    return {"Individual": "One person", "Joint clients": "Joint clients"}.get(client_type, f"A {client_type.lower()}")


def _person_rules(product, person, details, case, today, add):
    """The limit is the one of the day on which the client applied. The age is the one of today."""
    name, isa = person["full_name"], product == "isa"
    if born := dates.day_of(person["date_of_birth"]):
        age, youngest = dates.age(born, today), f"{product}_youngest"
        if age < case[youngest]:
            add("age", "product_too_young", youngest, "choice_later", name=name, age=age, limit=case[youngest])
        elif not isa and age > case["pension_oldest"]:
            add("age", "product_too_old", "pension_oldest", name=name, age=age, limit=case["pension_oldest"])
    crown = dict(choice="choice_crown_servant", ask_first="product_crown_servant") if isa else {}
    if person["country"] and person["country"] != HOME:
        add("residence", "product_abroad", f"{product}_holders", **crown, a_person_may_allow=isa, name=name, country=person["country"])
    elif details.get("lives_in_uk") == "No":
        add("residence", "product_not_ticked", "isa_holders", "choice_new_form", isa, "product_crown_servant", name=name)


def _payment_rules(product, details, case, today, add):
    amount, kind = details.get("first_amount"), details.get("first_kind")
    if product == "isa" and details and kind != TRANSFER:
        case["isa_year"]  # a tax year without a limit stops here, also when the amount is still missing
    if amount is None or kind is None:
        return
    if product == "account" or kind != TRANSFER:
        least = f"{product}_first_{'monthly' if kind == MONTHLY and product != 'account' else 'payment'}"
        if amount < case[least]:
            add("least", "product_least_monthly" if kind == MONTHLY else "product_least", least, "choice_least_monthly" if kind == MONTHLY else "choice_least", amount=amount, limit=case[least])
    if product == "isa" and kind != TRANSFER and amount > case["isa_year"]:
        add("most", "isa_most", "isa_year", "choice_most", amount=amount, limit=case["isa_year"])
    if product == "pension" and kind == SINGLE:
        most = case["pension_year"] * (100 - case["pension_tax_relief"]) // 100
        if amount > most:
            # The unused allowance of a client changes with the year, so a decision about it counts for one tax year only
            add(f"most:{rules.tax_year(today)}", "pension_most", "pension_year", "choice_allowance", a_person_may_allow=True, amount=amount, limit=most)
