"""Who works in the company. The CRM signs people in, and names the person for each page. This tool holds no account and no password of its own.

The list of the company is read again when its file changed, so a closed account or a new job counts at once, for the whole company in the same way.
"""
import openpyxl


class Staff:
    def __init__(self, file):
        self.file, self._read = file, (None, [])

    def rows(self):
        """Everyone in the company's list: sign-in name, name, job, team, and if the account is active or closed."""
        about = self.file.stat()
        mark = about.st_mtime_ns, about.st_size
        if self._read[0] != mark:
            book = openpyxl.load_workbook(self.file, read_only=True, data_only=True)
            self._read = mark, [row[:5] for row in book["Staff"].iter_rows(min_row=2, values_only=True) if row[0]]
            book.close()
        return self._read[1]

    def get(self, name):
        """The account as it is now, or None when it is closed or unknown."""
        return next((dict(name=one, person=person, job=job, team=team) for one, person, job, team, status in self.rows() if one == name and status == "Active"), None)
