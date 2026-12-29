"""Who looked at what, and who was refused. Every page and every request goes through here, so no page needs a line of its own."""
from app import aipage, checking, log, recordpage, reserve, reservedpage

AN_APPLICATION, A_PAPER = "Looked at the application", "Opened a paper of the application"
# A question looks like the application. One that belongs to the reserved part of the record is entered only there
LOOKED = {
    "/": "Looked at the list of applications",
    "/applications": "Looked at the list of applications",
    "/applications/{application_id}": AN_APPLICATION,
    "/applications/{application_id}/form": A_PAPER,
    "/applications/{application_id}/form-by-hand": A_PAPER,
    "/applications/{application_id}/write": AN_APPLICATION,
    "/please-check": "Looked at the list of things to check",
    "/please-check/{finding_id}": AN_APPLICATION,
    "/please-check/{finding_id}/paper": A_PAPER,
    "/look-again/{application_id}": AN_APPLICATION,
    "/messages": "Looked at the messages",
    "/messages/{message_id}": "Looked at a message",
    "/messages/{message_id}/letter": "Looked at a message",
    aipage.ADDRESS: "Looked at what the AI did",
    aipage.ADDRESS + "/{number}": "Looked at what the AI did",
    recordpage.ADDRESS: "Looked at the record",
    recordpage.OLD_ONES: "Looked at the list of what is due for deletion",
    "/tests": "Looked at the test report",
    "/tests/copy": "Looked at the test copy"}
OF_A_QUESTION = {"/please-check/{finding_id}": reserve.OPENED, "/please-check/{finding_id}/paper": reserve.OPENED_PAPER}  # for a question of the reserved part
NOT_A_VIEW = {"/link/ready", "/link/tasks", "/link/clients", "/link/copy/{client_id}", "/link/form/{form_id}", "/form/{form_id}/{key}", "/client/{client_id}", "/tests/report.pdf", "/please-check/{finding_id}/picture", reservedpage.ADDRESS}  # the CRM asks the first five for its own pages, and the copy has its own entry. A picture is a part of its page, and the PDF is the report of the Tests page. The address of a client only leads to its application. The last one is only in the reserved part
STARTED = {"/tests": "Started a test run", "/tests/copy/fill": "Made the test copy again", "/tests/copy/next": "Moved the date of the test copy", "/tests/copy/date": "Moved the date of the test copy"}
REFUSED, REFUSED_WITH = "Was refused", (403, 404, 405)
LONGEST = 200  # letters of an address. Somebody could send a very long one


def after(parts, account, method, path, route, given, status):
    """Called after each request. route: the address with its gaps, such as /messages/{message_id}. given: what stood in the gaps."""
    refused = status in REFUSED_WITH
    step = REFUSED if refused else LOOKED.get(route) if method == "GET" else STARTED.get(route)
    if not step or not refused and (not account or method == "GET" and status != 200):
        return
    if refused and not account and method == "GET":
        return  # nobody was named, so nothing was shown
    finding = checking.one(parts, given["finding_id"]) if "finding_id" in given and not refused else None
    with parts.database.change() as db:
        if finding and reserve.holds(db, finding["finding_id"]):
            return reserve.about(parts, db, OF_A_QUESTION[route], account["person"], finding)
        log.add(parts, db, step, account["person"] if account else log.NOBODY, finding["application_id"] if finding else _application(parts, given, path), f"{method} {path}"[:LONGEST] if refused else "")


def refused(parts, account, finding, what):
    """A click that the tool did not follow."""
    with parts.database.change() as db:
        if reserve.holds(db, finding["finding_id"]):
            return reserve.about(parts, db, reserve.REFUSED, account["person"], finding, what)
        log.add(parts, db, REFUSED, account["person"], finding["application_id"], what)


def _application(parts, given, path):
    """None for a try at a question: the application would show that this question exists."""
    number = given.get("application_id")
    if "message_id" in given:
        number = next((row["application_id"] for row in parts.database.rows("messages") if row["message_id"] == given["message_id"]), None)
    known = {row["application_id"] for row in parts.database.rows("applications")}
    return next((one for one in (number, *path.split("/")) if one in known), None)
