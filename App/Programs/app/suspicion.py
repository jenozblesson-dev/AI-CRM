"""Nobody may write a suspicion of money laundering into the CRM. Every text that staff type goes through here before anything is saved,
so the words are in no file, and no line says that somebody tried. The words of a client, in an email or letter, are never refused.

The list is the one of the core admin system (app/suspicion.py there), so both tools stop the same words.
"""
import re

PLAIN_WORDS = re.compile(r"""launder|\baml\b|\bmlro\b|reporting\ officer|suspicio|\bsuspect|proceeds\ of\ crime|(dirty|criminal)\ (money|funds|cash)
    |(hid(e|es|ing|den)?|unclear|unknown|not\ say|not\ tell|won.?t\ (say|tell))\b.{0,30}\bwhere\ (the|this|that|his|her|their)\ (money|funds|cash)""", re.X | re.I | re.S)
QUESTION = re.compile(r"\?\s*$|^\W*(who|what|when|where|which|why|how|is|are|was|were|do|does|did|can|could|may|must|should|has|have|show|list|give|find|tell me|count|explain)\b", re.I)


class Suspicion(Exception):
    """The page then shows the fixed message, and never the words."""


def in_text(text):
    return bool(PLAIN_WORDS.search(text or ""))


def keep_out(*texts):
    if any(map(in_text, texts)):
        raise Suspicion


def told_to_the_ask_box(text):
    """The Ask box also takes questions about the rules, such as "Who is the MLRO?". Only a statement counts there."""
    return in_text(text) and not QUESTION.search(text)
