"""How the path of an application and the list of applications look."""
from html import escape

from app import access, closing, dates, handover, opening, pages, status, texts, working_out
from app.pages import shown, table

NOTHING = "Nothing needs you now."


def needs_new_business(parts, may):
    """How many things wait for this person, with the way to the tasks of the CRM. There is no second list here."""
    text = pages.message(texts.write("ai_stopped", parts.today())) if parts.ai_stopped else ""
    if gap := dates.missing_soon(parts.today()):
        text += pages.message(texts.no_rule(parts.today(), gap))
    count = len(status.needs_you(parts, may))
    return text + (f'<p><a href="crm:/tasks">{count} {"thing needs" if count == 1 else "things need"} you, in your tasks</a></p>\n' if count else f"<p>{NOTHING}</p>\n")


def path(parts, application):
    """The step where the application stands is marked with a word, and not only with a colour."""
    items = "".join(f'<li{" aria-current=step" if mark == status.NOW else ""} class="{mark.lower()}"><strong>{escape(step)}</strong> <span>{mark}</span></li>'.replace("aria-current=step", 'aria-current="step"')
                    for step, mark in status.path(parts, application))
    return f'<ol class="path" aria-label="The path of this application">{items}</ol>\n'


def due(parts, application, may):
    """The date due as safe HTML, or why there is none."""
    if application["due_on"]:
        return shown(application["due_on"], "date")
    if not application["complete_on"]:
        return "Not complete yet"
    return escape(texts.day_or_gap(parts.today(), lambda: working_out.due_on(dates.day_of(application["complete_on"])), may.checks))


def applications(parts, rows, may):
    """rows: [(application, client)]. Late ones first, and then the ones that wait the longest. Who sees only the simple status sees no late one, also not from the order."""
    if not may.sees_stages:
        return table(["Application", "Client", "Status", "Date received"], [[_link(application), shown(client["client_name"]), access.shown_stage(may, application["stage"]), shown(application["received_on"], "date")]
                                                                            for application, client in sorted(rows, key=lambda pair: (pair[0]["received_on"], pair[0]["application_id"]))], "Applications")
    today, lines = parts.today(), []
    for application, client in rows:
        ended = application["stage"] in (opening.OPEN, closing.CLOSED)
        late = status.is_late(application, today)
        days = None if ended else (today - dates.day_of(application["received_on"])).days
        until = "" if ended else due(parts, application, may)
        if late:
            until = f"<strong>{'Late' if application['due_on'] < today.isoformat() else 'Today'}</strong><br>{until}"
        lines.append(((not late, -(days if days is not None else -1), application["application_id"]),
                      [_link(application), shown(client["client_name"]), shown(client["client_type"]), shown(client["product"]),
                       shown(application["stage"]), escape(pages.upper_first(waits_for(parts, application, may))), "" if days is None else str(days), until]))
    return table(["Application", "Client", "Client type", "Product", "Stage", "What we wait for", "Days since it came in", "Date due"], [line for _, line in sorted(lines, key=lambda pair: pair[0])], "Applications")


def _link(application):
    return f'<a href="/applications/{application["application_id"]}">{application["application_id"]}</a>'


def waits_for(parts, application, may):
    stage = application["stage"]
    if stage == handover.WITH_AML:
        return "The checks"
    if stage == status.checking.WAITS_FOR_CLIENT:
        return status.what_we_wait_for(parts, application, may)
    return {status.checking.WAITS: "New Business", handover.READY: "The last checks", status.checking.GOES_ON: "The tool"}.get(stage, "Nothing")
