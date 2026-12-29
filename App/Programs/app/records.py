"""Finds client records for one person. The access is checked here, in the search itself.

A field that the person may not see is never read, so it cannot reach a page, a file or the AI model by mistake.
"""
from app import possible


class Hidden(Exception):
    """The person may not see this part, or may not search by this field."""


class OnePersonAtATime(Exception):
    """The Data Protection Officer must name one client."""


class Records:
    def __init__(self, database, fields, others=None, new_business=tuple):
        """others: what the Ask box reads in the other tools (others.py). new_business: gives the names of the people in that team."""
        self.database = database
        self.fields = fields
        self.others = others
        self.new_business = new_business

    def visible(self, part, access):
        """The fields of a part that this person may see."""
        if part in self.fields.others:
            return self.others.visible(part, access)
        return [f.key for f in self.fields.parts[part].fields.values() if self._may_see(part, f, access)]

    def find(self, part, access, **where):
        """All records of a part in which each named field has exactly this value."""
        if part in self.fields.others:
            return self.others.rows(part, access, where.get("client_id"))
        self.fields.check(part, where)
        visible = self.visible(part, access)
        if not visible or not set(where) <= set(visible):
            raise Hidden(part)
        one_record = next(iter(self.fields.parts[part].fields))  # such as one paper, named by its own number
        if access.one_at_a_time and not {"client_id", one_record} & set(where):
            raise OnePersonAtATime(part)
        return self._rows(part, access, visible, where)

    def held(self, part, access, key):
        """All values of one field that this person may see. Only to say that no record has a value, so it is never shown."""
        return {row[key] for row in self._rows(part, access, self.visible(part, access), {})}

    def _rows(self, part, access, visible, where):
        columns = ", ".join(f'"{key}"' for key in visible)
        tests = " AND ".join(f'"{key}" IS ?' for key in where) or "1"
        with self.database.change() as db:
            rows, view = [dict(row) for row in db.execute(f'SELECT _item, {columns} FROM "{part}" WHERE _hidden IS NULL AND {tests} ORDER BY row', list(where.values()))], possible.View(db, access, self.new_business())
            rows = [view.of(part, row, row.pop("_item")) for row in rows]
        return [row for row in rows if row and not any(isinstance(row[key], possible.NotShown) for key in where) and self.row_group(part, row) in access.groups]

    def reads_danger(self, access, item):
        """The team leader reads the words of a possible client when somebody may be in danger (section 5, rule 10)."""
        with self.database.change() as db:
            return access.leads and possible.danger(db, item)

    def _may_see(self, part, field, access):
        if part == "papers":  # a person who may open one of the two kinds of papers. row_group then leaves out the other kind
            return bool(access.groups & {"E", "F"})
        return field.group in access.groups

    def row_group(self, part, row):
        """Papers and changes have their group in the row: it depends on the type of paper, or on the field that was changed."""
        if part == "papers":
            return self.fields.paper_group(row["type"])
        if part == "changes":
            if row["field"] == self.fields.parts["papers"].fields["original_by_post"].name:
                return self.fields.paper_group(next((paper["type"] for paper in self.database.rows("papers") if paper["paper_id"] == row["paper_id"]), None))
            return self.fields.group_of_name(row["field"])
        if part in ("ai_saves", "suggestions"):
            return self.fields.group_of_ai_row(row)
        return next(iter(self.fields.parts[part].fields.values())).group

    def find_clients(self, access, words):
        """Clients that fit all words in a name, a number, a phone number, an email address or the name of a linked person."""
        self._needs_client_group(access)
        everyone = {row["client_id"]: row for row in self._all("clients")}
        texts = {key: [row["client_id"], row["client_name"], row["main_contact"], row["email"], row["phone"]] for key, row in everyone.items()}
        for row in self._all("people"):
            texts[row["client_id"]].append(row["full_name"])
        wanted = words.lower().split()
        found = [key for key, text in texts.items() if all(word in " ".join(filter(None, text)).lower() for word in wanted)]
        return [row for key in found for row in self.find("clients", access, client_id=key)]

    def named(self, access, words):
        """The client whose whole name, number, phone number or email address a person typed into the search bar. Nothing when it fits two."""
        words = " ".join(words.lower().split())
        fits = [row["client_id"] for row in self._all("clients") if words in {str(row[key] or "").lower() for key in ("client_id", "client_name", "phone", "email")}] if words else []
        return fits[0] if len(fits) == 1 and self.find("clients", access, client_id=fits[0]) else None

    def _all(self, part):
        """Only group A is read here: names and contact details. It is used to find a client, and the result goes through find()."""
        keys = [f.key for f in self.fields.parts[part].fields.values() if f.group == "A"]
        with self.database.change() as db:
            return [dict(row) for row in db.execute(f"SELECT {', '.join(keys)} FROM {part} WHERE _hidden IS NULL ORDER BY row")]

    def _needs_client_group(self, access):
        if "A" not in access.groups:
            raise Hidden("clients")
