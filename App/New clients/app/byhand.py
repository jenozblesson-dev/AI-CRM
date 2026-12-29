"""New Business fills in the parts of a form by hand, when the AI is not running and a form waits.

The same parts as the two reading tools give, and the same rules for what makes sense there. After that everything goes on as usual.
"""
from html import escape

from app import checking, form, log, reading, status, working_out
from app.pages import facts

WHICH = "first_kind", "first_amount", "option", "letters_to", "ni_number", *form.YES_NO, "tax_year"
HOME = "My home address"


def fields_of(parts, application):
    """[the fields that this product and client type need], in the order of the form."""
    client = parts.crm.client(application["client_id"])["client"]
    known = parts.database.fields.parts["form_details"].fields
    return [known[key] for key in WHICH if reading.is_needed(key, client)]


def signers(parts, application):
    return parts.crm.client(application["client_id"])["people"]


def page(parts, application, client, given, message=""):
    """given: what the person typed before, so that a mistake costs nothing."""
    number, chosen = application["application_id"], given.getlist("signed_by") if given else []
    typed = lambda key: escape((given or {}).get(key, "") or "")  # noqa: E731
    parts_of_it = []
    for one in fields_of(parts, application):
        if one.key in form.YES_NO:
            parts_of_it.append(f'<label class="choice"><input type="checkbox" name="{one.key}" value="Yes"{" checked" if typed(one.key) else ""}> <span>{escape(form.sentence_of(one.key))}</span></label>')
        elif one.key in reading.CHOICES:
            options = "".join(f'<option{" selected" if typed(one.key) == escape(value) else ""}>{escape(value)}</option>' for value in reading.CHOICES[one.key][1].values())
            parts_of_it.append(f'<p><label>{escape(one.name)}<select class="below" name="{one.key}"><option value="">Empty on the form</option>{options}</select></label></p>')
        else:
            parts_of_it.append(f'<p><label>{escape(one.name)}<input class="below" name="{one.key}" value="{typed(one.key)}" autocomplete="off"></label></p>')
    people = "".join(f'<label class="choice"><input type="checkbox" name="signed_by" value="{escape(who["person_id"])}"{" checked" if who["person_id"] in chosen else ""}> <span>{escape(who["full_name"])}</span></label>'
                     for who in signers(parts, application))
    return facts([("Application", f'<a href="/applications/{number}">{number}</a>'), ("Client", escape(client["client_name"]))]) + f"""{message}
<p><a href="/applications/{number}/form" target="_blank">Open the whole form</a>. Copy what stands on it. Leave a part empty when it is empty there, and the client is asked for it.</p>
<form method="post" action="/applications/{number}/form-by-hand">
<fieldset><legend>What stands on the form</legend>{"".join(parts_of_it)}</fieldset>
<fieldset><legend>Who signed and wrote a date beside it?</legend>{people}
<p><label>The last of these dates<input class="below" type="date" name="signed_on" value="{typed("signed_on")}"></label></p></fieldset>
<button>Save these details</button></form>
"""


def save(parts, application, account, given):
    """Everything is saved together, or nothing is. When the AI or another person was faster, their details stay."""
    number, record = application["application_id"], parts.crm.client(application["client_id"])
    paper = working_out.latest_form(record)
    read = {}
    for one in fields_of(parts, application):
        words = (given.get(one.key) or "").strip()
        read[one.key] = ("Yes" if words else "No") if one.key in form.YES_NO else reading.as_value(one.key, words) if words else None
        if words and read[one.key] is None:
            raise checking.NotPossible(f"This does not look like the {status.lower_first(one.name)}. Please type it as it stands on the form.")
    names = [who["full_name"] for who in record["people"] if who["person_id"] in given.getlist("signed_by")]
    signed_on = form.a_date(given.get("signed_on") or "")
    if names and not signed_on:
        raise checking.NotPossible("This does not look like the date of the signature. A form without a date does not count as signed.")
    signed = {"signed_by": ", ".join(names) or None, "signed_on": signed_on if names else None}
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM form_details WHERE application_id = ? AND paper_id = ?", [number, paper["paper_id"]]).fetchone():
            raise checking.AlreadyDone
        db.execute("DELETE FROM form_details WHERE application_id = ?", [number])  # an older form
        parts.database.add_inside(db, "form_details", application_id=number, paper_id=paper["paper_id"], **read, **signed)
        log.add(parts, db, "Filled in the application form by hand", account["person"], number, paper["paper_id"])
