"""Asks another tool on this laptop, over its link. The key goes to the address that was given and nowhere else. No proxy is used, and no answer leads on to another address."""
import http.client
import os
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit

LONGEST = 10  # seconds
SHORTEST_KEY = 20


class Silent(Exception):
    """No answer that can be used. number: what came in place of 200, or None."""

    def __init__(self, number=None):
        super().__init__(number or "no answer")
        self.number = number


class _NoOtherAddress(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        """The key goes to this tool and nowhere else."""


class Door:
    def __init__(self, address, key):
        self.address, self._key = address.rstrip("/"), key
        self._ask_with = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoOtherAddress)

    def ask(self, path, body=None, kind="application/json"):
        """The answer as bytes. With a body it is a POST, without one a GET."""
        asked = urllib.request.Request(self.address + path, body, {"Authorization": f"Bearer {self._key}", "Content-Type": kind})
        try:
            with self._ask_with.open(asked, timeout=LONGEST) as answer:
                if answer.status != 200:
                    raise Silent(answer.status)
                return answer.read()
        except urllib.error.HTTPError as error:
            raise Silent(error.code) from None
        except (OSError, http.client.HTTPException):  # also when the time is over
            raise Silent from None


def from_the_environment(address_in, key_in, who):
    """The door to a tool, or None when nothing is given. Half of the two details is a mistake, so nobody takes practice answers for the real ones."""
    address, key = os.environ.pop(address_in, ""), os.environ.pop(key_in, "")
    if not address and not key:
        return None
    if not address or len(key) < SHORTEST_KEY or urlsplit(address).hostname != "127.0.0.1":
        sys.exit(f"{who} needs both {address_in}, an address on this laptop, and {key_in}.")
    return Door(address, key)
