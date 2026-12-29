"""Asks the AI model on this laptop, through Ollama. The model's name is in settings.json, and nowhere else."""
import base64
import json
import threading
import urllib.request
from contextlib import contextmanager
from pathlib import Path

SETTINGS = Path(__file__).resolve().parent.parent / "settings.json"
TRIES = 3  # the first answer, and two corrections


class ModelStopped(Exception):
    """Ollama is not running, or did not answer."""


class NoUsableAnswer(Exception):
    """The model answered, but the answer did not fit after all tries."""


def settings():
    return json.loads(SETTINGS.read_text(encoding="utf-8"))


def ollama(body):
    """Sends a request to Ollama on this laptop. It never goes to the internet."""
    request = urllib.request.Request(settings()["address"] + "/api/chat", headers={"Content-Type": "application/json"}, data=json.dumps(body).encode())
    no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with no_proxy.open(request, timeout=300) as answer:
            return json.load(answer)
    except OSError as error:
        raise ModelStopped(str(error)) from error


def is_there():
    """Is Ollama running? Nothing is asked."""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(settings()["address"] + "/api/version", timeout=30):
            return True
    except OSError:
        return False


def choice(options):
    return {"type": "string", "enum": list(options)}


def form(**fields):
    """The form that the model must fill in."""
    return {"type": "object", "properties": fields, "required": list(fields)}


class Model:
    def __init__(self, send=ollama):
        self.send = send
        self.one_at_a_time = threading.Lock()
        self.asked = 0  # how often the model was asked, for the report of a test run
        self.questions = 0  # how many people wait for an answer now
        self.no_question = threading.Condition()

    @contextmanager
    def a_person_waits(self):
        """While a person waits for an answer, no new step of a paper starts."""
        with self.no_question:
            self.questions += 1
        try:
            yield
        finally:
            with self.no_question:
                self.questions -= 1
                self.no_question.notify_all()

    def let_people_go_first(self):
        with self.no_question:
            self.no_question.wait_for(lambda: not self.questions)

    def ask(self, text, fields, check, most_words=400, pictures=()):
        """Asks until check() accepts the filled in form. check() gives the problem in words, or nothing."""
        talk = [{"role": "user", "content": text} | ({"images": [base64.b64encode(picture).decode() for picture in pictures]} if pictures else {})]
        for _ in range(TRIES):
            self.asked += 1
            with self.one_at_a_time:
                reply = self.send({"model": settings()["model"], "messages": talk, "stream": False, "think": False, "keep_alive": "30m", "format": fields,
                                   "options": {"temperature": 0, "seed": 1, "num_ctx": 4096, "num_predict": most_words}})["message"]["content"]
            try:
                answer = json.loads(reply)
                problem = check(answer)
            except (ValueError, KeyError, TypeError, AttributeError):
                answer, problem = None, "This is not a complete answer in the form that was asked."
            if not problem:
                return answer
            talk += [{"role": "assistant", "content": reply}, {"role": "user", "content": f"{problem} Please answer again."}]
        raise NoUsableAnswer(problem)
