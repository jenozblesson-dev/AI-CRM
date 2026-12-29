"""Opens an account after a person in the AML team approved the client, when all 7 opening checks are true (section 7, step 9).

No page and no request can open an account in another way. The click for a switch that is off goes through the same checks.
"""
from app import ai_record, aml, checking, closing, gate, handover, log, messages, needs, policy, products, replies, rules, texts, undo, working_out
from app.checking import ToLook

OPEN, IN_CRM = "Open", "Not open yet"
CHECK = "check:"  # how the codes of a failed check begin
CHECKS = "approved", "unchanged", "papers", "product", "waits", "crm", "switch"
SWITCH_OFF = f"{CHECK}switch"
SET_BACK = "back:"
TRANSFER = "Transfer from another provider"
OF_THE_CLIENT = "client_name", "client_type", "country", "main_contact", "email", "phone", "prefers"
OF_A_PERSON = "person_id", "role", "full_name", "date_of_birth", "nationality", "country", "address"


def step(parts, application_id):
    """Looks at an approved application."""
    application = handover._application(parts, application_id)
    if application["stage"] != handover.READY:
        return
    if closing.a_file_waits(parts.crm.client(application["client_id"])):
        _take_back(parts, application)
        return
    try:
        failed = failed_checks(parts, application)
    except aml.NotReached:  # nothing opens without a new answer, and the next rounds try again
        failed = None
    if failed is None or failed:
        _take_back(parts, application)
    if failed is None:
        return
    checking.sync(parts, application_id, CHECK, failed)
    if not failed and _make_account(parts, application):
        _open(parts, application)


def by_person(parts, application, finding, account, opened):
    """The click for the case that automatic opening is off. All other checks must be true in this moment."""
    if closing.a_file_waits(parts.crm.client(application["client_id"])):
        raise checking.NotPossible(texts.write("file_waits_first", parts.today()))
    try:
        failed = failed_checks(parts, application) if application["stage"] == handover.READY else None
    except aml.NotReached:
        raise checking.NotPossible(texts.write("checks_not_reached", parts.today())) from None
    if failed is None or any(one.code != SWITCH_OFF for one in failed):
        _take_back(parts, application)
    if failed is None:
        raise checking.AlreadyDone
    if any(one.code != SWITCH_OFF for one in failed):
        raise checking.NotPossible(failed[0].words)
    if not _make_account(parts, application):
        raise checking.NotPossible(texts.write("account_not_made", parts.today()))
    _open(parts, application, finding, account["person"], opened)


# The account in the policy admin system comes first

ASKED, MADE, TAKEN_BACK = "Asked", "Made", "Taken back"


def _opening_of(db, number):
    """The opening that counts now, as (its number, its state), or None."""
    row = db.execute("SELECT opening, opening_state FROM account_openings WHERE application_id = ? AND opening_state != ?", [number, TAKEN_BACK]).fetchone()
    return tuple(row) if row else None


def _state(db, number, opening, state):
    db.execute("UPDATE account_openings SET opening_state = ? WHERE application_id = ? AND opening = ?", [state, number, opening])


def _make_account(parts, application):
    """True when the account is there. The number is saved before the question goes out, so after a stop the same line goes out again and nothing is made twice.
    The reason for a "no" is never here. Only the AML team sees it."""
    number = application["application_id"]
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        if not (known := _opening_of(db, number)):
            [before] = db.execute("SELECT COUNT(*) FROM account_openings WHERE application_id = ?", [number]).fetchone()
            known = before + 1, ASKED
            parts.database.add_inside(db, "account_openings", application_id=number, opening=known[0], opening_asked_on=parts.today().isoformat(), opening_state=ASKED)
    try:
        made = parts.policy.make(line_for_the_account(parts, application, known[0]))
    except policy.Over:  # the next round uses the next number
        with parts.database.change() as db:
            _state(db, number, known[0], TAKEN_BACK)
        made = False
    except policy.NotReached:
        made = False
    (parts.account_waits.discard if made else parts.account_waits.add)(number)
    return made


def line_for_the_account(parts, application, opening):
    """All that the policy admin system needs to make the account. Never the number of the pass, and nothing about the checks."""
    record = parts.crm.client(application["client_id"])
    client, details = record["client"], next(row for row in parts.database.rows("form_details") if row["application_id"] == application["application_id"])
    return dict(application_id=application["application_id"], opening=opening, client_id=client["client_id"], product=client["product"], opened_on=parts.today().isoformat(),
                first_kind=details["first_kind"], first_amount=details["first_amount"], option=details["option"], transfer_wanted="Yes" if details["first_kind"] == TRANSFER else "No",
                opening_charge=messages.opening_charge(client, parts.today()), client={key: client[key] for key in OF_THE_CLIENT},
                people=[{key: who[key] for key in OF_A_PERSON} for who in record["people"]])


def _take_back(parts, application):
    """The tool stopped after the account was made or the CRM was told, and now a check is not true any more. When the policy admin system does not answer, the next round tries again."""
    number = application["application_id"]
    with parts.database.change() as db:
        known = _opening_of(db, number)
    if known:
        try:
            if parts.policy.take_back(number, known[0]):
                with parts.database.change() as db:
                    _state(db, number, known[0], TAKEN_BACK)
        except policy.NotReached:
            pass
    record = parts.crm.client(application["client_id"])
    if record["client"]["status"] == OPEN and record.get("opened_by") == application["application_id"]:
        parts.crm.set_status(application["client_id"], IN_CRM, number)


# The 7 checks

def failed_checks(parts, application):
    """What is not true, in the words for New Business. None when the case is with the AML team again. NotReached when the AML agent does not answer. The list is worked out again with today's date."""
    working_out.work_out(parts, application, parts.crm.client(application["client_id"]))
    number, today = application["application_id"], parts.today()
    # 1. The AML agent says "Approved" now, for the last time that the case was passed on
    try:
        approved = handover.reach(parts, lambda: parts.aml.answer(application["client_id"]))
    except aml.NoCase:
        approved = None
    if not approved or approved.answer != aml.APPROVED or not approved.approval_number or approved.pass_number != handover.last_pass(parts, number):
        _back_to_the_aml_team(parts, application)
        return None
    # 2. Nothing changed since the case was passed on
    record = parts.crm.client(application["client_id"])
    if handover.mark_of(record) != handover.last_hand_over(parts, number)["handed_data"]:
        handover.pass_on(parts, application)
        return None
    failed = []

    def add(check, words=None, **gaps):
        place = CHECKS.index(check) + 1
        failed.append(ToLook(f"{CHECK}{check}", checking.OPENING, texts.write(words or f"check_{check}", today, place=place, **gaps), f"Opening check {place}"))

    # 3. Every paper is there and in date today
    rows = [row for row in parts.database.rows("needed_papers") if row["application_id"] == number]
    names = {who["person_id"]: who["full_name"] for who in record["people"]} | {None: record["client"]["client_name"]}
    missing = [f"{row['type']} of {names[row['person_id']]}" for row in rows if row["state"] != needs.GOOD]
    if missing or not rows:
        add("papers", what=", ".join(missing))
    # 4. The product rules are true today
    details = next((row for row in parts.database.rows("form_details") if row["application_id"] == number), None) or {}
    people = [one for one in record["people"] if not needs.is_a_firm(one["full_name"])]
    waiting = [row for row in checking.open_ones(parts) if row["application_id"] == number and not (row["finding_code"] or "").startswith(CHECK)] if rows else []
    allowed = {row["finding_code"] for row in parts.database.rows("findings") if row["application_id"] == number and row["decision"] == checking.MAY_HOLD}
    try:
        broken = [one.words for one in products.problems(record["client"], people, details, working_out.days_of(application, details, today), today) if f"{one.code}{checking.MAY_ALLOW}" not in allowed]
    except rules.NoRule as gap:  # such as the pension allowance of a new tax year
        broken = [texts.no_rule(today, gap)]
    if broken:
        add("product", what=" ".join(broken))
    # 5. The form is signed, every detail is confirmed, and nothing waits for a person
    if not details or any(row["finding_kind"] != checking.PRODUCT or not broken and row["draft_state"] == checking.SENT for row in waiting) or replies.unread(parts, application, record):
        add("waits")
    # 6. The client is not open yet in the CRM. A stop right after the CRM was told, and before this tool saved it, does not count
    status = record["client"]["status"]
    if status != IN_CRM and not (status == OPEN and record.get("opened_by") == number) or not record["confirmed"]:
        add("crm", status=status)
    if record.get("possible_second_record") == "Yes":
        add("crm", "check_second_record")
    # 7. Automatic opening is on
    if not failed and not gate.may_work_alone(parts, gate.OPENING):
        add("switch")
    return failed


def _back_to_the_aml_team(parts, application):
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("UPDATE applications SET stage = ? WHERE application_id = ? AND stage = ?", [handover.WITH_AML, application["application_id"], handover.READY]).rowcount:
            log.add(parts, db, "The checks started again", log.TOOL, application, day_only=True)


# Opening

def _open(parts, application, finding=None, who=None, opened=None):
    """The status in the CRM, the welcome message, the list for the core admin system and the line about the work are saved together, or none of them."""
    number, today = application["application_id"], parts.today()
    record = parts.crm.client(application["client_id"])
    client = record["client"]
    details = next(row for row in parts.database.rows("form_details") if row["application_id"] == number)
    welcome = messages.welcome(parts, application, record)
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("UPDATE applications SET stage = ?, opened_on = ? WHERE application_id = ? AND stage = ?", [OPEN, today.isoformat(), number, handover.READY]).rowcount:
            raise checking.AlreadyDone
        log.add(parts, db, ai_record.OPENED, who or log.TOOL, number, by=["account_first_payment", "photo_id", "company_opening"])
        if finding:
            checking.close(parts, db, finding, who, checking.OPENED, checking.OPEN_IT)
        parts.database.add_inside(db, "ready_for_core_admin", application_id=number, client_id=client["client_id"], product=client["product"], opened_on=today.isoformat(), first_kind=details["first_kind"],
                                  first_amount=details["first_amount"], option=details["option"], transfer_wanted="Yes" if details["first_kind"] == TRANSFER else "No", opening_charge=messages.opening_charge(client, today))
        if who:
            ai_record.suggested(parts, db, gate.OPENING, ai_record.RULE, application=application, about="Account", detail="Opening", words="Open the account", group="K", source="The 7 opening checks",
                                decision=ai_record.TAKEN, changed_to=None, who=who, opened=opened)
        else:
            ai_record.done_alone(parts, db, gate.OPENING, ai_record.OPENED, client["client_id"], "The approval after the checks", "All 7 opening checks", ai_record.RULE)
        messages.send_or_prepare(parts, db, application, welcome)
        opening = _opening_of(db, number)[0]
        _state(db, number, opening, MADE)
        parts.crm.set_status(client["client_id"], OPEN, number, opening)


def reasons(parts):
    """A fixed list, because somebody could write a suspicion into a free text."""
    return parts.database.fields.parts["set_backs"].fields["set_back_because"].choices


def line_of(parts, application):
    """The line of the tool about this opening, or None when a person clicked."""
    return undo.line_of(parts, application["client_id"], ai_record.OPENED, application["opened_on"]) if application["stage"] == OPEN else None


def set_back(parts, application, account, reason, why, mistake):
    """The Head of New Business puts an opened account back to "Not open yet". It opens again only after a person says so."""
    number = application["application_id"]
    if reason not in reasons(parts):
        raise checking.NotPossible("Please choose why the account is set back.")
    line = line_of(parts, application)
    if missing := undo.what_is_missing(parts, line, why, mistake):
        raise checking.NotPossible(missing)
    if application["stage"] != OPEN:
        raise checking.AlreadyDone
    with parts.database.change() as db:
        known = _opening_of(db, number)
    try:
        taken = parts.policy.take_back(number, known[0])  # asked first. Only after its yes the CRM changes
    except policy.NotReached:
        raise checking.NotPossible(texts.write("account_not_reached", parts.today())) from None
    if not taken:
        raise checking.NotPossible(texts.write("account_stays", parts.today()))
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("UPDATE applications SET stage = ?, opened_on = NULL WHERE application_id = ? AND stage = ?", [handover.READY, number, OPEN]).rowcount:
            raise checking.AlreadyDone
        db.execute("DELETE FROM ready_for_core_admin WHERE application_id = ?", [number])
        _state(db, number, known[0], TAKEN_BACK)
        undo.save(parts, db, line, why, mistake, account["person"])
        parts.database.add_inside(db, "set_backs", application_id=number, set_back_on=parts.today().isoformat(), set_back_by=account["person"], set_back_because=reason)
        log.add(parts, db, f'Set the account back to "{IN_CRM}": {reason}', account["person"], number)
        checking.add(parts, db, number, checking.SET_BACK, texts.write("set_back", parts.today(), who=account["person"], reason=reason), "Account", finding_code=f"{SET_BACK}{parts.moment()}")
        parts.crm.set_status(application["client_id"], IN_CRM, number)
