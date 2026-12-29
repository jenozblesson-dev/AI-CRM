"""Works out where an application stands: the product rules, the registers, unusual papers and the list of what we need.

Everything here is a fixed rule. It runs again in each round of the loop, so a change in the CRM counts within a minute.
"""
from app import again, checking, dates, log, needs, products, registers, rules, texts, unusual
from app.checking import ToLook
from app.pages import day

FORM = "Application form"
LIST_RULES = "photo_id", "proof_of_address", "pension_first_payment", "isa_first_payment", "account_first_payment"  # their documents say what we need
NEW_FORM_BECAUSE = {checking.ORDER: "form_order", checking.NOT_OURS: "form_not_ours"}  # the reason in texts.json


def latest_form(record):
    return max((paper for paper in record["papers"] if paper["type"] == FORM), key=lambda paper: paper["paper_id"], default=None)


def work_out(parts, application, record):
    """When a rule has no value yet, such as for a new tax year, the application waits for New Business. An old value is never used.

    Gives False while the form waits for a reader or for a person, because the list is not up to date then."""
    number, waits, ready = application["application_id"], [], True
    try:
        ready = _work_out(parts, application, record)
    except rules.NoRule as gap:
        waits = [ToLook("rule:none", checking.PRODUCT, texts.no_rule(parts.today(), gap), "Product rule")]
        checking.sync(parts, number, "product:most", [])  # such a question names the number of the old tax year
    checking.sync(parts, number, "rule:", waits)
    return ready


def days_of(application, details, today):
    """Which day decides about which rule, for this application."""
    year = details["tax_year"] if details and details["tax_year"] else None
    return rules.Case(received=dates.day_of(application["received_on"]), form_year=rules.tax_year_in(year) if year else today, check_year=today, check=today)


def _work_out(parts, application, record):
    number, today = application["application_id"], parts.today()
    state = _form_state(parts, number, record)
    if not state:
        return False
    form_need, details = state
    case = days_of(application, details, today)
    record = look_in_registers(parts, application, record, case)
    client, people = record["client"], record["people"]
    problems = products.problems(client, [one for one in people if not needs.is_a_firm(one["full_name"])], details or {}, case, today)
    found = [ToLook(one.code + (checking.MAY_ALLOW if one.a_person_may_allow else ""), checking.PRODUCT, one.words, "Product rule") for one in problems]
    explained = _explained(parts, number, record, details or {}, found)
    checking.sync(parts, number, "product:", [one for one in found if one.code not in {row.code for row in explained}] + explained)
    checking.sync(parts, number, "owners:", _ownership(parts, record, case))
    look_at_papers(parts, application, record)
    findings = [row for row in parts.database.rows("findings") if row["application_id"] == number]
    copies = frozenset(row["paper_id"] for row in findings if row["decision"] == checking.NEW_COPY)
    sent_again = again.papers(again.emails(application, record))
    listed = needs.everything(record, details, form_need, case, today, product_fits=not problems and not explained,
                              checking=frozenset(row["form_field"] for row in findings if row["form_field"] and not row["decided_on"]),
                              copies=copies, again=sent_again)
    listed += _asked_by_the_aml_team(parts, number, record, case, today, copies, sent_again)
    checking.sync(parts, number, "differs:", _different_details(record, listed))
    looked_at = {row["paper_id"] for row in findings if row["finding_kind"] == checking.PAPER and row["paper_id"] and not row["decided_on"]}
    _save(parts, number, listed, looked_at)
    checking.sync(parts, number, "call:", _wrong_too_often(parts, number, record))
    return True


def _explained(parts, number, record, details, found):
    """The questions about a product whose reason only time took away, such as an age, after New Business explained it to the client. A person closes them, or a change
    by the client, so that no two messages contradict each other. A question with the number of an old tax year is different: it closes on 6 April."""
    kept, now = [], {(one.code, one.words) for one in found}
    people = [one for one in record["people"] if not needs.is_a_firm(one["full_name"])]
    for row in checking.open_ones(parts):
        code = row["finding_code"] or ""
        if row["application_id"] != number or not code.startswith("product:") or code.startswith("product:most") or row["draft_state"] != checking.SENT or (code, row["what"]) in now:
            continue
        that_day = dates.day_of(row["draft_on"])
        before = products.problems(record["client"], people, details, days_of(_application(parts, number), details, that_day), that_day)
        if code.removesuffix(checking.MAY_ALLOW) in [one.code for one in before] and not any((paper.get("added_on") or "") > row["draft_on"] for paper in record["papers"] if paper["type"] == FORM):
            kept.append(ToLook(code, checking.PRODUCT, row["what"], row["about"]))
    return kept


def _application(parts, number):
    return next(row for row in parts.database.rows("applications") if row["application_id"] == number)


def _asked_by_the_aml_team(parts, number, record, case, today, copies, sent_again):
    """Only a paper that came after the AML team asked counts. After that it stays the one that counts."""
    hand_over = next((row for row in reversed(parts.database.rows("hand_overs")) if row["application_id"] == number), None)
    known, people = set(hand_over["handed_papers"].split()) if hand_over else set(), {who["person_id"]: who for who in record["people"]}
    for row in parts.database.rows("needed_papers"):
        if row["application_id"] == number and row["asked_by"] == needs.AML_TEAM:
            papers = [one for one in record["papers"] if one["paper_id"] not in known or one["paper_id"] == row["paper_id"]]
            yield needs.asked_by_the_aml_team(row["type"], people.get(row["person_id"]), papers, case, today, copies, sent_again)


def look_at_papers(parts, application, record):
    """This is also done while the AML team has the case, because a client can send another paper then."""
    checking.sync(parts, application["application_id"], "paper:", _unusual(parts, application, record))


def _form_state(parts, number, record):
    """(what the list says about the form, its details). None while the form waits for a reader or for a person."""
    paper = latest_form(record)
    if not paper:
        return needs.Need(needs.FORM), None
    read = next((row for row in parts.database.rows("form_details") if row["application_id"] == number and row["paper_id"] == paper["paper_id"]), None)
    if read:
        return needs.Need(needs.FORM, needs.GOOD), read
    refused = next((row for row in parts.database.rows("findings") if row["application_id"] == number and row["paper_id"] == paper["paper_id"] and row["decision"] == checking.NEW_FORM), None)
    return (needs.Need(needs.FORM, needs.NOT_RIGHT, wrong=texts.write(NEW_FORM_BECAUSE[refused["finding_kind"]], parts.today())), None) if refused else None


# The registers

def look_in_registers(parts, application, record, case):
    """Looks a company up, and again when the last look-up is too old. The note becomes a paper of the client in the CRM."""
    client, today, number = record["client"], parts.today(), application["application_id"]
    if client["client_type"] != "Company":
        return record
    limit = dates.months_before(today, case["register_check"]).isoformat()
    for register in [registers.COMPANY] + [registers.REGULATOR] * (client["regulated"] == "Yes"):
        known = [row for row in parts.database.rows("look_ups") if row["application_id"] == number and row["register"] == register and row["looked_up"] == client["client_name"]]
        if known and known[-1]["looked_up_on"] >= limit:
            continue
        entry, kind = registers.look_up(client["client_name"], register), registers.NOTE[register]
        if not any(paper["type"] == kind and paper["issue_date"] == today.isoformat() for paper in record["papers"]):
            parts.crm.file_paper(client["client_id"], kind, today.isoformat(), registers.note(entry, today), {"company": client["client_name"]})
        with parts.database.change() as db:
            parts.database.add_inside(db, "look_ups", application_id=number, looked_up=client["client_name"], register=register, register_status=entry.status,
                                      owners_shown=entry.owners_in_words, looked_up_on=today.isoformat())
            log.add(parts, db, "Looked the company up in a register", log.TOOL, number, by=["register_check"])
    return parts.crm.client(client["client_id"])


def _ownership(parts, record, case):
    """The cases in which it is not clear who owns the money. A closed company goes to the AML team, with what is there."""
    client, people, found = record["client"], record["people"], []
    if client["client_type"] == "Company":
        company = registers.look_up(client["client_name"], registers.COMPANY)
        firm = registers.look_up(client["client_name"], registers.REGULATOR) if client["regulated"] == "Yes" else None
        if stopped(company, firm):
            return []
        found += registers.ownership_problems(people, company)
        if firm and firm.status == registers.NOT_THERE:
            found.append(("owners:firm-not-there", f"{client['client_name']} says that it is a regulated firm, but it is not in the regulator's register."))
        found += [(f"owners:behind:{who['person_id']}", f"{who['share_owned']}% belongs to another company or trust: {who['full_name']}. We need to know the people behind it.")
                  for who in people if (who["share_owned"] or 0) > case["owner_above"] and needs.is_a_firm(who["full_name"])]
    if client["client_type"] == "Trust":
        deed = next((paper for paper in reversed(record["papers"]) if paper["type"] == "Trust deed"), None)
        if deed and unusual.names_a_group(parts.crm.file_of(client["client_id"], deed["paper_id"]), people):
            found.append(("owners:group", "The trust deed names a group of people, and not each person."))
    return [ToLook(code, checking.OWNERS, words, "Who owns the money") for code, words in found]


def is_stopped(client):
    company = registers.look_up(client["client_name"], registers.COMPANY)
    return stopped(company, registers.look_up(client["client_name"], registers.REGULATOR) if client["regulated"] == "Yes" else None)


def stopped(company, firm):
    """Document 26: a closed company, or a permission that is not active, goes to the AML team at once."""
    return company.status not in (registers.ACTIVE, registers.NOT_THERE) or bool(firm) and firm.status not in (registers.ACTIVE, registers.NOT_THERE)


# Papers

def _unusual(parts, application, record):
    found, client_id = [], record["client"]["client_id"]
    names = {who["person_id"]: who["full_name"] for who in record["people"]}
    for paper in record["papers"]:
        if paper["type"] in registers.NOTE.values():
            continue  # our own note
        file = parts.crm.file_of(client_id, paper["paper_id"])
        signs = unusual.signs(paper, file, _papers_before(parts, application, record, paper), parts.today())
        if paper["type"] in needs.FOR_THE_CHECKS and unusual.has_the_number(file):
            signs = [*signs, (unusual.THE_NUMBER, unusual.NOT_FOR_THE_CHECKS)]
        for code, words in signs:
            whose = f" of {names[paper['person_id']]}" if paper["person_id"] in names else ""
            found.append(ToLook(f"paper:{paper['paper_id']}:{code}", checking.PAPER, words, f"{paper['type']}{whose}", paper["paper_id"]))
    for email in again.of_another_client(again.emails(application, record)):
        found.append(ToLook(f"paper:other:{email['contact_id']}", checking.PAPER, f"The email of {day(email['date'])} brought a file that already belongs to another client.", "Reply of the client"))
    return found


def _papers_before(parts, application, record, paper):
    """The papers of other people that were there before this one: in older applications, and earlier in this one."""
    for older in parts.database.rows("applications"):
        if older["application_id"] < application["application_id"]:
            for one in parts.crm.client(older["client_id"])["papers"]:
                yield f"application {older['application_id']}", one, parts.crm.file_of(older["client_id"], one["paper_id"])
    for one in record["papers"]:
        if one["paper_id"] < paper["paper_id"] and one["person_id"] != paper["person_id"]:
            yield "another person in this application", one, parts.crm.file_of(application["client_id"], one["paper_id"])


def _different_details(record, listed):
    """Only for the papers that count, and never for one that the client must send again anyway."""
    people, papers = {who["person_id"]: who for who in record["people"]}, {paper["paper_id"]: paper for paper in record["papers"]}
    found = []
    for need in listed:
        if need.state == needs.GOOD and need.paper_id and need.person_id:
            person, paper = people[need.person_id], papers[need.paper_id]
            for name, on_form, on_paper in unusual.differences(paper, person):
                shown = [day(value) if name == "date of birth" else value for value in (on_form, on_paper)]
                found.append(ToLook(f"differs:{need.paper_id}:{name}", checking.DIFFERS,
                                    f"The {name} of {person['full_name']} is not the same. On the form: {shown[0]}. On the {paper['type'].lower()}: {shown[1]}.",
                                    f"{paper['type']} of {person['full_name']}", need.paper_id))
    return found


def _wrong_too_often(parts, number, record):
    """The same paper was not right too many times. A person calls, and the tool writes no more about it."""
    today = parts.today()
    names = {who["person_id"]: who["full_name"] for who in record["people"]} | {None: record["client"]["client_name"]}
    return [ToLook(f"call:{row['type']}:{row['person_id'] or ''}:{row['wrong_times']}{':more' if row['asked_by'] == needs.AML_TEAM else ''}", checking.CALL,
                   texts.write("call_client", today, what=row["type"], who=names[row["person_id"]], times=row["wrong_times"]), f"{row['type']} of {names[row['person_id']]}", row["paper_id"])
            for row in parts.database.rows("needed_papers")
            if row["application_id"] == number and row["state"] == needs.NOT_RIGHT and row["wrong_times"] >= rules.value("not_right_times", today)]


# Saving

def _save(parts, number, listed, looked_at):
    """The new list, the stage and the dates belong together."""
    today = parts.today()
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        before = {(row["person_id"], row["type"], row["asked_by"]): row for row in db.execute("SELECT * FROM needed_papers WHERE application_id = ?", [number])}
        rows = []
        for need in listed:
            old = before.get((need.person_id, need.type, need.asked_by)) or dict.fromkeys(("asked_on", "received_on", "told_on", "wrong_times", "came_again", "state", "wrong", "paper_id", "ask_on_portal"))
            state = needs.RECEIVED if need.paper_id in looked_at else need.state
            wrong = need.wrong if state == needs.NOT_RIGHT else None
            as_before = (old["state"], old["wrong"], old["paper_id"]) == (state, wrong, need.paper_id)
            another = need.paper_id and (old["state"], old["paper_id"]) != (state, need.paper_id)
            wrong_again = max(bool(another), need.came_again - (old["came_again"] or 0)) if state == needs.NOT_RIGHT else 0
            rows.append(dict(application_id=number, person_id=need.person_id, type=need.type, state=state, wrong=wrong, asked_on=old["asked_on"],
                             received_on=old["received_on"] or (today.isoformat() if state != needs.NEEDED else None), paper_id=need.paper_id,
                             wrong_times=(old["wrong_times"] or 0) + wrong_again, came_again=need.came_again, told_on=old["told_on"] if as_before else None,
                             ask_on_portal=old["ask_on_portal"] or needs.on_the_portal(need.type), asked_by=need.asked_by))
        if [dict(row) | {"row": None} for row in before.values()] != [row | {"row": None} for row in rows]:
            db.execute("DELETE FROM needed_papers WHERE application_id = ?", [number])
            for row in rows:
                parts.database.add_inside(db, "needed_papers", **row)
            if _without_waiting(before.values()) != _without_waiting(rows):
                log.add(parts, db, "Worked out what we need", log.TOOL, number, by=LIST_RULES)
        checking.set_stage(parts, db, number)
        [stage] = db.execute("SELECT stage FROM applications WHERE application_id = ?", [number]).fetchone()
        if stage == checking.GOES_ON:  # nothing is missing and nobody has to look
            db.execute("UPDATE applications SET complete_on = ? WHERE application_id = ? AND complete_on IS NULL", [today.isoformat(), number])
            _set_due(db, number)
        elif stage in (checking.WAITS, checking.WAITS_FOR_CLIENT):
            db.execute("UPDATE applications SET complete_on = NULL, due_on = NULL WHERE application_id = ?", [number])


def due_on(complete):
    return dates.add_working_days(complete, rules.Case(complete=complete)["days_open"])


def _set_due(db, number):
    """When the bank holidays of that year are not known yet, only this date waits. The application goes on."""
    [complete] = db.execute("SELECT complete_on FROM applications WHERE application_id = ?", [number]).fetchone()
    try:
        db.execute("UPDATE applications SET due_on = ? WHERE application_id = ? AND due_on IS NULL", [due_on(dates.day_of(complete)).isoformat(), number])
    except rules.NoRule:
        pass


def set_missing_due_dates(parts):
    """For applications that were complete before the next year was added to the list."""
    waiting = [row for row in parts.database.rows("applications") if row["complete_on"] and not row["due_on"]]
    if waiting:
        with parts.database.change() as db:
            for row in waiting:
                _set_due(db, row["application_id"])


def _without_waiting(rows):
    """A paper that a person looked at and found fine only changes from Received to Right. The record does not say so, because the missing entry would show
    which paper went to the AML team in place of that."""
    return [(row["person_id"], row["type"], row["asked_by"], needs.GOOD if row["state"] == needs.RECEIVED else row["state"], row["wrong"], row["paper_id"]) for row in rows]
