"""Asks the AI model through Ollama. Client data never leaves this laptop."""
import base64
import json
import threading
import urllib.request
from urllib.parse import urlsplit

from app import settings

THIS_LAPTOP = {"127.0.0.1", "localhost", "::1"}
SECONDS = 300  # the first answer after a pause is slow, because the model is loaded first
LOOKS = 10  # seconds to wait for the list of models
_one_at_a_time = threading.Lock()


class ModelStopped(Exception):
    """Ollama is not running, or did not answer. The work waits for the next round."""


class NotThisLaptop(Exception):
    """The settings name an address on another computer."""


def only_this_laptop(address):
    if urlsplit(address).hostname not in THIS_LAPTOP:
        raise NotThisLaptop(address)


def picture(png):
    """A picture in the form that Ollama wants."""
    return base64.b64encode(png).decode()


def is_there():
    """True when Ollama runs and has the model of the settings. It only looks at the list, so no model is loaded."""
    chosen = settings.load()
    only_this_laptop(chosen["address"])
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(chosen["address"] + "/api/tags", timeout=LOOKS) as answer:
            return chosen["model"] in {one["name"] for one in json.load(answer)["models"]}
    except (OSError, ValueError, KeyError):
        return False


def ask(messages, schema, most_words=700):
    """One question to the model. Gives its answer as text, in the form of the schema."""
    chosen = settings.load()
    only_this_laptop(chosen["address"])
    body = {"model": chosen["model"], "messages": messages, "format": schema, "stream": False, "think": False, "keep_alive": "30m",
            "options": {"temperature": 0, "seed": 1, "num_ctx": 4096, "num_predict": most_words}}
    request = urllib.request.Request(chosen["address"] + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with _one_at_a_time, no_proxy.open(request, timeout=SECONDS) as answer:
            return json.load(answer)["message"]["content"]
    except (OSError, ValueError, KeyError) as error:
        raise ModelStopped(str(error)) from error
