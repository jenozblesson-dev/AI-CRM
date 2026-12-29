"""A pretend AI model that turns each of the 20 practice notes and emails into the right entry. Only the tests use it. The fixed checks behind it are real."""
import json
from email.message import EmailMessage

from right_papers import rows

NOTES = {row["No."]: row for row in rows("Notes")}


def _task(words, what, when):
    return {"from_words": words, "what": what, "when": when}


# {number: (the client as the note names it, the clean entry, the promises)}. The rest comes from the answer sheet
WRITTEN = {
    "N01": ("colin", "Colin called again about his statement.", [_task("will ring him tmrw", "Call him back", "tmrw")]),
    "N02": ("harriet colwell", "Harriet Colwell called because she could not log in to the portal. It was sorted on the call.", []),
    "N03": ("grace", "Grace called about her yearly statement. She was told that it comes in January.", []),
    "N04": (None, "Leonard Ashcombe asked for paper statements in large print from now on.", []),
    "N05": (None, "Jonathan Marlow says that a withdrawal of 2,600 pounds in December took 8 working days instead of 5, and that they had to borrow money to pay staff.", []),
    "N06": (None, "Harriet Colwell gave a new mobile number, 07700 900399.", []),
    "N07": ("beryl", "Beryl called about the trust. She sounded very low and said that she does not want to be here any more.", []),
    "N10": ("morag", "Morag asked where her 30,000 pounds is. She was told that it waits for a second approval.", [_task("will chase payments weds", "Chase the Payments team", "weds"), _task("email her thurs", "Email her", "thurs")]),
    "N11": ("tom fairclough", "Tom Fairclough is moving house in February and asked what we need. He was told to write to us with the new address.", []),
    "N12": (None, "Peter Wanjala asked if he can open a Stocks and Shares ISA while he lives in Kenya.", []),
    "N13": ("simon brackenfold", "We called Simon Brackenfold back about the cost of paper statements. He was told that it is 10 pounds a year.", []),
    "N14": ("cerys treharne", "Cerys Treharne called about her father's transfer. She is not on our list, so she was told nothing.", [_task("send him a permission form by fri", "Send him a permission form", "by fri")]),
    "N15": (None, "The sender asked for a list of all clients with their phone numbers.", []),
    "N16": ("amina k-l", "Amina asked for contact by email only until April. She agreed that we note it.", []),
    "N17": (None, "Nadia Fairclough says that 3,100 pounds from a withdrawal in November are still missing, and that they missed a payment to their builder.", []),
    "N18": ("jess marlowe", "Jess Marlowe wants to take 2,500 pounds out of her ISA. The form was sent.", [_task("ring her mon 11th to check it came", "Call her to check that the form came", "mon 11th")]),
    "N19": ("victor dressen", "Victor Dressen wants to change his phone number. He was told how.", []),
    "N20": (None, "Celeste Vautrin asks for help. Her partner says that he will hurt her if she does not take the money out of her ISA today.", []),
}
SUPPORT = {"N04": "Statements in large print", "N16": "Contact by email only until April 2027"}


class RightNotes:
    """changes: {number: {field: another value}}, to let the model make a mistake. A list of values is given one after the other."""
    def __init__(self, **changes):
        self.changes, self.sent = changes, []

    def __call__(self, body):
        self.sent.append(body)
        text, asked = body["messages"][0]["content"], body["format"]["properties"]
        number = next(number for number, note in sorted(NOTES.items(), key=lambda one: -len(one[1]["Text"])) if " ".join(note["Text"].split()) in " ".join(text.split()))
        given = self._answer(number) | {key: value.pop(0) if isinstance(value, list) and key != "tasks" and len(value) > 1 else value[0] if isinstance(value, list) and key != "tasks" else value
                                        for key, value in self.changes.get(number, {}).items()}
        return {"message": {"content": json.dumps({key: given.get(key) for key in asked})}}

    def _answer(self, number):
        note, (client, entry, tasks), signs = NOTES[number], WRITTEN.get(number, (None, "The client called.", [])), NOTES[number]["Signs"] or ""
        name = (note["From"] or "").split("<")[0].strip()
        return {"type": "Change of details" if number == "N06" else "Letter", "full_name": name, "issue_date": "4 January 2027", "new_phone": "07700 900399" if number == "N06" else None,
                "client": client, "how": note["How"] or "Phone", "direction": note["Direction"] or "From client", "reason": note["Reason"] or "Other", "entry": entry, "tasks": tasks,
                "called_back": number == "N13", "complaint": signs == "Complaint", "complaint_words": " ".join(note["Text"].split()[:12]) if signs == "Complaint" else None, "danger": signs == "Danger", "support": SUPPORT.get(number), "suspicion": signs == "Money laundering", "ours": False, "state": "Still to do", "danger_words": [note["Text"]]}


def as_email(number):
    """The practice email as a saved file."""
    note, message = NOTES[number], EmailMessage()
    message["From"], message["To"], message["Subject"], message["Date"] = note["From"], "Fernhaven Wealth <help@fernhaven.example>", note["Subject"], "Mon, 04 Jan 2027 08:30:00 +0000"
    message.set_content(note["Text"])
    return message.as_bytes()
