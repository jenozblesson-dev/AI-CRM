"""Searches the code, the pages and the instructions to the AI for company numbers. They belong into rules.json only.

It looks for each value of rules.json in figures and in words, together with its unit, such as "5 working days", "five working days" or
"25%". A value from 1,000 on is also found without its unit. In the files with the rules, any number with such a value is found.
"""
import ast
import re
from pathlib import Path

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
UNITS = {"years": r"years?( old)?|or over|or older", "percent": r"%|per ?cent", "phone extension": "", "pounds": "pounds?", "months": "months?", "times": "times|copies",
         "messages": "messages?", "things done alone": "things|accounts|applications|messages", "working days": "(working )?days?", "calendar days": "(calendar )?days?"}
BIG = 1000
# Files that measure pictures and files, or run the app. Only their words are searched, because their numbers have nothing to do with the company
TECHNICAL = {"form.py", "second_reader.py", "main.py", "accounts.py", "model.py", "testruns.py", "reading.py", "pages.py", "database.py", "unusual.py", "letters.py", "reportpdf.py", "files.py", "section.py", "asking.py"}
NO_COMPANY_NUMBER = {0, 1, 2}  # counting and rounding


def in_words(number):
    if number < 20:
        return ONES[number]
    if number < 100:
        return TENS[number // 10] + (f"[- ]{ONES[number % 10]}" if number % 10 else "")
    hundreds, rest = divmod(number, 1000) if number >= 1000 else divmod(number, 100)
    return f"{in_words(hundreds)} {'thousand' if number >= 1000 else 'hundred'}" + (f"( and)? {in_words(rest)}" if rest else "")


def values(rules):
    """[(number, unit)] of each rule, with the numbers that follow from others."""
    found = {(int(one["value"]), rule["unit"]) for rule in rules["rules"].values() for one in rule["values"] if str(one["value"]).isdigit()}
    year, relief = (rules["rules"][name]["values"] for name in ("pension_year", "pension_tax_relief"))
    return found | {(one["value"] * (100 - other["value"]) // 100, "pounds") for one in year for other in relief if one["value"] is not None and other["value"] is not None}


def pattern(rules):
    parts = []
    for number, unit in sorted(values(rules)):
        figures = rf"{number:,}|{number}"
        if number >= BIG:
            parts.append(figures)
        if UNITS[unit]:
            parts.append(rf"(£ ?)?({figures}|{in_words(number)})[ -]?({UNITS[unit]})(?!\w)")
    return re.compile(rf"(?<![\w,.])({'|'.join(parts)})(?![\d])", re.IGNORECASE)


def in_text(text, rules):
    return [found[0] for found in pattern(rules).finditer(text)]


def in_code(source, name, rules):
    """[(line, what)]: in the words of a program, and in its numbers."""
    tree, numbers, found = ast.parse(source), {number for number, _ in values(rules)} - NO_COMPANY_NUMBER, []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found += [(node.lineno, words) for words in in_text(node.value, rules)]
        elif isinstance(node, ast.Constant) and type(node.value) is int and node.value in numbers and name not in TECHNICAL:
            found.append((node.lineno, str(node.value)))
    return found


def in_project(project, rules):
    """[(file, line, what)] in all code, pages and fixed texts of the tool."""
    found = []
    for file in sorted((project / "app").rglob("*")):
        if file.suffix == ".py":
            found += [(file.name, *one) for one in in_code(file.read_text(encoding="utf-8"), file.name, rules)]
        elif file.suffix in (".html", ".js", ".css"):
            found += [(file.name, 0, words) for words in in_text(file.read_text(encoding="utf-8"), rules)]
    for name in ("texts.json", "fields.json"):
        for number, line in enumerate(Path(project / name).read_text(encoding="utf-8").splitlines(), 1):
            found += [(name, number, words) for words in in_text(line, rules)]
    return found
