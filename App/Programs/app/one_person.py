"""Everything that the CRM holds about one person, in one PDF, for the Data Protection Officer (REC-03, document 18). The CRM keeps no copy of it."""
from html import escape

from app import files, saves
from app.pages import shown_text, table
from app.pdf import Pdf
from app.texts import say
from app.updates import NAMES


def people_of(records, may, client_id):
    return records.find("people", may, client_id=client_id)


def body(client, people):
    """The person must be chosen, because a joint client, a company or a trust has more than one."""
    rows = [[escape(row["full_name"]), escape(row["role"] or ""), f'<form method="post" action="/one-person/{client["client_id"]}"><input type="hidden" name="person" value="{row["person_id"]}">'
             f'<button>Collect the data<span class="unseen"> of {escape(row["full_name"])}</span></button></form>'] for row in people]
    return f"<p>{escape(say('mlro_before_you_send'))}</p>\n" + table(["Person", "Role", "One PDF"], rows, "People")


def collect(records, may, client, person, today, place_of, application=None, updates=(), wishes=()):
    """client and person: their rows. place_of: gives the place of the file of a paper."""
    client_id, listed = client["client_id"], records.fields.parts
    others = [row for row in people_of(records, may, client_id) if row["person_id"] != person["person_id"]]
    pdf = Pdf(f"Data about {person['full_name']}, {client_id}")
    pdf.add(f"What the CRM holds about {person['full_name']}", "title")
    pdf.add(f"Collected on {shown_text(today, 'date')}")
    pdf.add(say("mlro_before_you_send"))
    pdf.add(say("only_the_crm"))
    if others:
        pdf.add(say("others_at_this_client", count=len(others)))
    papers = []
    for part in listed.values():
        if part.key == "clients":
            rows = [client]
        elif part.key == "people":
            rows = [person]
        else:
            rows = records.find(part.key, may, client_id=client_id)
        if part.key == "papers":  # a paper of somebody else at the same client is left out
            rows = papers = [row for row in rows if row["person_id"] in (None, person["person_id"])]
        pdf.add(f"{part.name}: {len(rows)}", "heading")
        for row in rows:
            for key, field in part.fields.items():
                if key in row and (row[key] not in (None, "") or part.key in ("clients", "people")):
                    pdf.add(f"{field.name}: {shown_text(row[key], field.kind)}")
            pdf.add("")
    if application:  # what the part behind "New clients" holds
        pdf.add("New clients", "heading")
        for part in application["parts"]:
            pdf.add(part["name"], "heading")
            for name, value in part["rows"]:
                pdf.add(f"{name}: {value}")
            pdf.add("")
    if updates:
        pdf.add(f"What other tools told the CRM: {len(updates)}", "heading")
        for one in updates:
            pdf.add(f"{shown_text(one['day'], 'date')}: {one['words']}{', ' + one['about'] if one['about'] else ''}. From {NAMES[one['tool']]}")
        pdf.add("")
    for day, data in wishes:  # the client named other people in it, so it stands apart from the papers
        pdf.add(f"Wishes form from the client portal, {shown_text(day, 'date')}", "heading")
        pdf.add(say("portal_wishes_check"))
        pdf.add_file(data, ".pdf")
    for paper in papers:
        place, name = place_of(paper["file"]), f"{paper['type']}, {paper['paper_id']}"
        if not place.is_file():
            pdf.add(f"{name}: {say('paper_file_missing')}")
            continue
        data, kind = saves.read(place), files.kind_of(paper["file"])
        pdf.add(f"The paper itself: {name}", "heading")
        if kind == ".eml":
            pdf.add(data.decode("utf-8", "replace"))
        else:
            pdf.add_file(data, kind)
    return pdf.file()
