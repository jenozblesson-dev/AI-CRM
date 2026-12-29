"""A file that a client sent again, and that the CRM did not file a second time. The CRM says which paper it is.

Each email of the CRM's link has the list "already_held": the number of the paper, or only that it belongs to another client.
"""
from app import closing, crm


def emails(application, record):
    """What this client wrote since the application came in."""
    return [one for one in record.get("contacts", ()) if one["direction"] == closing.FROM_CLIENT and one["how"] == "Email" and one["date"] >= application["received_on"]]


def papers(some_emails):
    """[(the number of a paper of this client that came again, the day)], once for each time."""
    return [(paper, email["date"]) for email in some_emails for paper in email.get("already_held", ()) if paper != crm.OF_ANOTHER_CLIENT]


def of_another_client(some_emails):
    """Those with a file that belongs to another client."""
    return [email for email in some_emails if crm.OF_ANOTHER_CLIENT in email.get("already_held", ())]
