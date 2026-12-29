"""For joined_four.py: runs the real policy admin system with the real AML part, and does what the people there do. It is a program of its own, because the CRM and this tool both call their code "app".

One line of JSON in, {"do": ..., ...}, and one line out, {"gave": ...} or {"failed": ...}. The key comes from the environment.
"""
import json
import re
import sys
import tempfile
import urllib.error
from pathlib import Path

import joined


def kept_of(folder):
    return [file for file in (folder / "app-data").rglob("*") if file.is_file()]


def main():
    out, sys.stdout = sys.stdout, sys.stderr  # what the tests print does not come between the answers
    source, aml = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        admin = joined.admin = joined.Admin(source, Path(folder), aml)
        admin.start()
        team = joined.Team()

        def again():
            admin.start()
            team.browsers.clear()

        def has_case(client):
            try:
                return 'name="review"' in team.ask("mlro", f"/aml/client/{client}")
            except urllib.error.HTTPError:
                return False

        can = {"has_case": has_case, "decide": lambda client, choice, need=(): team.decide(client, choice, need), "accounts": lambda client: admin.accounts(client), "stop": admin.stop, "start": again,
               "number_in_the_aml_part": lambda: [file.name for file in kept_of(admin.aml) if re.search(joined.A_NUMBER, joined.text_of(file))],
               "hint_in_the_admin": lambda: [file.name for file in [*kept_of(admin.folder), admin.output] if re.search(joined.A_HINT, file.read_bytes().decode("latin-1"))]}
        try:
            print(json.dumps({"gave": "ready"}), file=out, flush=True)
            for line in sys.stdin:
                asked = json.loads(line)
                try:
                    given = {"gave": can[asked.pop("do")](**asked)}
                except Exception as problem:
                    given = {"failed": f"{type(problem).__name__}: {problem}"[:3000]}
                print(json.dumps(given), file=out, flush=True)
        finally:
            admin.stop()


if __name__ == "__main__":
    main()
