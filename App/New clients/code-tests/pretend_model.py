"""A pretend AI model for the code tests. It answers in the same form as Gemma, from the values that a test gives it."""
import json

from app import form, reading


class PretendModel:
    """details: what this model "reads", with the names of fields.json. A test can give it wrong values on purpose."""

    def __init__(self, details, orders=(), wrong_line_times=0):
        self.details, self.orders, self.wrong_line_times = details, list(orders), wrong_line_times
        self.messages, self.asked = [], 0

    def __call__(self, messages, schema):
        self.messages.append(list(messages))
        self.asked += 1
        answer = {}
        for name in schema["required"]:
            if name == "orders":
                answer[name] = self.orders
            elif name == "signatures":
                names = (self.details.get("signed_by") or "").split(", ")
                answer[name] = [{"name": who, "signed": True, "date": reading.shown("signed_on", self.details.get("signed_on")) or ""} for who in names if who]
            elif name in reading.WRITTEN:
                value = reading.shown(name, self.details.get(name))
                answer[name] = {"line": value or "", "value": value}
            elif name in reading.TICKED:
                ticked = self.details.get(name) == "Yes"
                answer[name] = (form.TICKED if ticked else form.NOT_TICKED) if "enum" in schema["properties"][name] else ticked
            elif "properties" in schema["properties"][name]:  # each box of a typed form
                answer[name] = {words: form.TICKED if ours == self.details.get(name) else form.NOT_TICKED for words, ours in form.ONE_OF[name].items()}
            else:  # the words beside the box
                answer[name] = next((words for words, ours in form.ONE_OF[name].items() if ours == self.details.get(name)), None)
        if self.wrong_line_times and "first_amount" in answer:
            self.wrong_line_times -= 1
            answer["first_amount"]["line"] = "this line is not on the form"
        return json.dumps(answer)
