"""What can be checked about the look without a browser. The rest is in look_at_pages.py, which opens every page."""
import re

from helpers import PROJECT, AppTest, unittest

from app import steps

OURS = (PROJECT / "app" / "static" / "new-clients.css").read_text(encoding="utf-8")
LOOK = (PROJECT.parent / "Programs" / "app" / "static" / "base.css").read_text(encoding="utf-8") + OURS  # the colors are those of the CRM


def light(color):
    color = "".join(2 * one for one in color) if len(color) == 3 else color
    parts = [int(color[at:at + 2], 16) / 255 for at in (0, 2, 4)]
    red, green, blue = (one / 12.92 if one <= 0.04045 else ((one + 0.055) / 1.055) ** 2.4 for one in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one, other):
    dark, bright = sorted((light(one), light(other)))
    return (bright + 0.05) / (dark + 0.05)


class TheLook(AppTest):
    def test_the_contrast_of_the_colors(self):
        color = dict(re.findall(r"--(\w+):#(\w+)", LOOK))
        for words in "ink", "soft", "main":
            for behind in "page", "mist", "mark":
                self.assertGreaterEqual(contrast(color[words], color[behind]), 4.5, (words, behind))
        self.assertGreaterEqual(contrast("fff", color["main"]), 4.5)
        for edge in "edge", "focus":
            self.assertGreaterEqual(contrast(color[edge], color["page"]), 3, edge)

    def test_the_outline_of_the_focus_is_never_taken_away(self):
        self.assertIn(":focus-visible{outline:3px solid", LOOK)
        self.assertNotRegex(LOOK, r"outline:(0|none)")

    def test_our_look_changes_nothing_of_the_crm(self):
        rules = re.sub(r"/\*.*?\*/|@media\([^)]*\)\{", "", OURS, flags=re.S)
        for names in re.findall(r"([^{}]+)\{", rules):
            for name in re.split(r",(?![^(]*\))", names):
                self.assertTrue(name.strip().startswith(".new-clients "), name)

    def test_everything_that_can_be_clicked_is_a_link_or_a_button(self):
        for file in (PROJECT / "app").glob("*.py"):
            self.assertNotRegex(file.read_text(encoding="utf-8"), r"onclick|tabindex=\"-|tabindex=\"[1-9]", file.name)

    def test_the_steps_of_an_application_have_words_and_not_only_a_color(self):
        steps.run_once(self.parts)
        page = self.sign_in("newbusiness").get("/applications/AP-0001").text
        self.assertRegex(re.sub(r"<[^>]+>", " ", page), r"Application\s+Done\s+Papers\s+Now\s+Checks\s+Later\s+Open\s+Later")

    def test_wide_tables_have_a_name_and_can_be_reached(self):
        steps.run_once(self.parts)
        for address in "/applications", "/tests", "/done-by-the-ai":
            for table in re.findall(r'<div class="wide"[^>]*>', self.sign_in("headnewbusiness").get(address).text):
                self.assertRegex(table, r'tabindex="0" role="region" aria-label="[^"]+"')


if __name__ == "__main__":
    unittest.main()
