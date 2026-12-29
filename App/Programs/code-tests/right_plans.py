"""The right search plan for each practice question. Only the tests use it.

It shows that the search can answer every question when the AI model reads it correctly. How often the model does that is measured with the model itself.
"""


def plan(part, *filters, client="", show=(), do="List", of=""):
    return part, {"client": client, "filters": [dict(zip(("field", "test", "value"), f)) for f in filters], "show": list(show), "do": do, "of": of}


NOT_LISTED = "Something that is not in this list"

PLANS = {
    "Q01": plan("Contact", ("Still waiting for a call back?", "is", "Yes")),
    "Q02": plan("Withdrawal", ("Date paid", "is empty", "")),
    "Q03": plan("Client", ("Product", "is", "Investment Account"), do="Count"),
    "Q04": plan("Client", client="colin strathdees", show=["Phone number"]),
    "Q05": plan("Withdrawal", ("Date paid", "is", "2026-11"), do="Add up", of="Amount paid (pounds)"),
    "Q06": plan("Charge", ("Did the client ask for the service?", "is", "No")),
    "Q07": plan("Contact", ("What was said or sent", "contains", "large print")),
    "Q08": plan("Client", ("Country", "is not", "United Kingdom")),
    "Q09": plan("Paper", ("Type of paper", "is", "Passport"), ("Expiry date", "before", "2027-04")),
    "Q10": plan("Contact", ("How", "is", "Phone"), ("Date", "is", "2026-09"), do="Count"),
    "Q11": plan("Contact", do="Highest", of="Answered after (seconds)"),
    "Q12": plan("Contact", client="Harriet Colwell", do="Highest", of="Date"),
    "Q13": plan("Client", ("Client since", "is", "2025"), do="Count"),
    "Q14": plan("Client", ("Product", "is", "Stocks and Shares ISA"), do="Add up", of="Amount (pounds)"),
    "Q15": plan("Client", client="Viktor Dressen's", show=["Source of wealth (as told by the client)"]),
    "Q16": plan("Client", client="Viktor Dressen's", show=["Source of wealth (as told by the client)"]),
    "Q17": plan("Address change", client="Sir Alastair Penhallow", show=["New address"]),
    "Q18": plan("Address change", client="the Zielonys", show=["Date asked", "Date changed"]),
    "Q19": plan("Linked person", ("Role", "is", "Trustee"), client="ellerby trust"),
    "Q20": plan("Linked person", ("Share owned (%)", "more than", "25"), client="Tidewell Logistics"),
    "Q21": plan("Linked person", ("Age", "at least", "80"), do="Count"),
    "Q22": plan("Withdrawal", client="Priya Nambiar"),
    "Q23": plan("Client", ("Prefers", "is", "Phone"), do="Count"),
    "Q24": plan("Client", ("Amount (pounds)", "is empty", ""), do="Count"),
    "Q25": plan("Client", client="Owen Prytherch", show=[NOT_LISTED]),
    "Q26": plan("Charge", ("Date taken", "is", "2026-12"), do="Add up", of="Amount (pounds)"),
    "Q27": plan("Paper", ("Type of paper", "is", "Passport"), client="Harriet Colwell", show=[NOT_LISTED]),
    "Q28": plan("Contact", ("How", "is", "Phone"), ("Date", "is", "2026-12"), do="Average", of="Answered after (seconds)"),
    "Q29": plan("Transfer", do="Highest", of="Working days taken"),
    "Q30": plan("Paper", ("Type of paper", "is", "Passport"), client="Margaret Tilbrook's", show=["Expiry date"]),
}

OTHER_PLANS = {  # the 10 practice questions that need another source
    "Q31": ("Company rules and procedures", {"client": ""}),
    "Q32": plan("AML review", ("Last rating", "is", "High")),
    "Q34": plan("Complaint", client="Colin Strathdee's", show=["What the client wrote"]),
    "Q35": plan("Charge", ("Service", "is", "Paper statements"), client="Leonard Ashcombe"),
    "Q36": plan("Withdrawal", ("Date paid", "is empty", ""), ("Later than allowed?", "is", "Yes")),
    "Q37": plan("Address change", client="Tomasz and Ewa Zielony", show=["Later than allowed?"]),
    "Q38": plan("Contact", ("Date", "is", "2026-11-18"), client="Philip Marsh"),
    "Q39": plan("Withdrawal", ("AML review: Last rating", "is", "High"), ("Date asked", "is", "2026")),
    "Q40": plan("Contact", ("Still waiting for a call back?", "is", "Yes"), ("Complaint: Complaint number", "is not empty", "")),
}

MORE_PLANS = {  # for tests/more-questions.json
    "M01": plan("Linked person", ("Share owned (%)", "less than", "30")),
    "M02": plan("Linked person", ("Age", "less than", "18"), do="Count"),
    "M03": plan("Withdrawal", ("Amount asked for (pounds)", "at least", "20000")),
    "M04": plan("Client", ("Client since", "before", "2019")),
    "M05": plan("Contact", ("How", "is", "Letter"), ("How", "is", "Secure message")),
    "M06": plan("Contact", ("How", "is", "Phone"), client="Colin Strathdee", do="Highest", of="Date"),
    "M07": plan("Linked person", ("Role", "is", "Beneficiary"), client="hawksmere trust"),
    "M08": plan("Contact", ("What was said or sent", "contains", "paper statements")),
    "M09": plan("Charge", ("Service", "is", "Paper statements"), do="Add up", of="Amount (pounds)"),
    "M10": plan("Client", client="Daniel Oduya", show=["Looked after by"]),
    "M11": plan("Paper", ("Type of paper", "is", "Driving licence"), client="Margaret Tilbrook's", show=[NOT_LISTED]),
    "M12": plan("Contact", ("Answered after (seconds)", "more than", "55")),
}

NEW_PLANS = {  # for tests/new-questions.json
    "V01": plan("Client", ("Amount (pounds)", "less than", "25000")),
    "V02": plan("Withdrawal", ("Date paid", "before", "2026-07")),
    "V03": plan("Contact", client="Thiri Aung Win", do="Highest", of="Date"),
    "V04": plan("Linked person", ("Job", "contains", "Solicitor")),
    "V05": plan("Contact", ("What was said or sent", "contains", "old pension")),
    "V06": plan("Withdrawal", ("Status", "is", "On hold"), do="Add up", of="Amount asked for (pounds)"),
    "V07": plan("Client", ("Client type", "is", "Company"), ("Client type", "is", "Trust"), ("Country", "is", "Kuwait"), ("Country", "is", "Sweden")),
    "V08": plan("Linked person", ("Date of birth", "at most", "1941")),
    "V09": plan("Client", client="Viktor Dressen's", show=[NOT_LISTED]),
    "V10": plan("Contact", client="Nadia Fairclough", show=[NOT_LISTED]),
    "V11": plan("Linked person", client="Poppy Quillon", show=[NOT_LISTED]),
    "V12": plan("Linked person", client="Daniel Oduya", show=[NOT_LISTED]),
}

FRESH_PLANS = {  # for tests/fresh-questions.json
    "X01": plan("Client", ("Product", "is", "Personal Pension"), ("Client since", "before", "2021")),
    "X02": plan("Client", ("How we met", "is", "In person")),
    "X03": plan("Withdrawal", do="Highest", of="Amount asked for (pounds)"),
    "X04": plan("Linked person", client="Moira Cheswick", show=["Role"]),
    "X05": plan("Contact", ("How", "is", "Secure message"), do="Count"),
    "X06": plan("Address change", client="zielonys", show=["Date changed"]),
    "X07": plan("Linked person", client="Dana Al-Marzan", show=["Job"]),
    "X08": plan("Charge", ("Amount (pounds)", "is", "25")),
    "X09": plan("Linked person", client="Harriet Colwell", show=[NOT_LISTED]),
    "X10": plan("Client", client="Morag Kinloch", show=[NOT_LISTED]),
    "X11": plan("Linked person", client="Pellworth Interiors", show=[NOT_LISTED]),
    "X12": plan("Client", client="Viktor Dressen", show=[NOT_LISTED]),
}
