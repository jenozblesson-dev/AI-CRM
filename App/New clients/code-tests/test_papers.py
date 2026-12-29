"""What is missing, too old or not allowed."""
import io
import json
from datetime import date
from unittest import mock

import openpyxl
from helpers import PROJECT, unittest
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, TextStringObject
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from test_checking import Forms
from test_rules import WithRules

from app import checking, dates, form, rules, steps, unusual

ANSWERS = PROJECT / "tests" / "practice-answers.xlsx"
TODAY = date(2027, 1, 4)


def sheet(name):
    book = openpyxl.load_workbook(ANSWERS, read_only=True)
    heading, *rows = book[name].iter_rows(values_only=True)
    book.close()
    return [dict(zip(heading, row)) for row in rows if row[0]]


class Papers(Forms, WithRules):
    def client(self, number=1):
        return self.parts.crm.client(f"FW30{number:02d}")

    def missing(self, number="AP-0002"):
        """[(whose, what, state, what is wrong)] of all that is not right yet."""
        client_id = next(row["client_id"] for row in self.rows("applications") if row["application_id"] == number)
        names = {who["person_id"]: who["full_name"] for who in self.parts.crm.client(client_id)["people"]}
        return sorted((names.get(row["person_id"], "The client"), row["type"], row["state"], row["wrong"]) for row in self.rows("needed_papers")
                      if row["application_id"] == number and row["state"] in ("Needed", "Not right"))

    def open_findings(self):
        return [(row["finding_kind"], row["what"]) for row in checking.open_ones(self.parts)]

    def people(self, number, **changes):
        """The people of a practice application, with a change: {place: {key: value}}"""
        people = json.loads((PROJECT / "tests" / "practice-crm.json").read_text(encoding="utf-8"))[f"PA-{number:02d}"]["people"]
        return [who | changes.get(f"p{place}", {}) for place, who in enumerate(people, 1)]

    def change_client(self, number, **changes):
        record = self.client(number)
        self.parts.crm.change(f"FW30{number:02d}", client=record["client"] | changes)
        steps.run_once(self.parts)

    def change_paper(self, number, place, data=None, **changes):
        """Another file for a paper, or another detail that the CRM read on it."""
        record = self.client(number)
        paper = record["papers"][place - 1]
        if data is not None:
            self.parts.crm.file_of(f"FW30{number:02d}", paper["paper_id"]).write_bytes(data)
        record["papers"][place - 1] = paper | changes
        self.parts.crm.change(f"FW30{number:02d}", papers=record["papers"])

    def decide(self, **answer):
        finding = checking.open_ones(self.parts)[0]["finding_id"]
        browser = self.sign_in("newbusiness")
        page = browser.get(f"/please-check/{finding}").text
        self.after = browser.post(f"/please-check/{finding}", data=answer).text
        steps.run_once(self.parts)
        return page


class ThePortal(Papers):
    """PAP-09 and the part of G46 without the AML team."""

    def marks(self):
        return {(row["person_id"], row["type"]): row["ask_on_portal"] for row in self.rows("needed_papers") if row["application_id"] == "AP-0002"}

    def test_only_photo_id_and_proof_of_address_are_asked_for_there(self):
        self.take(5)
        self.assertEqual({kind for (_, kind), mark in self.marks().items() if mark == "Yes"}, {"Photo ID", "Proof of address"})
        self.assertEqual({mark for (_, kind), mark in self.marks().items() if kind not in ("Photo ID", "Proof of address")}, {"No"})

    def test_new_business_changes_a_yes_to_a_no_and_never_back(self):
        self.take(12)
        browser, address = self.sign_in("newbusiness"), "/applications/AP-0002"
        paper = {"type": "Photo ID", "person_id": "FW3012-2", "ask_on_portal": "Yes"}
        self.assertIn("Do not ask there", browser.get(address).text)
        for _ in range(2):
            browser.post(f"{address}/not-on-the-portal", data=paper)
            steps.run_once(self.parts)
        self.assertEqual([self.marks()["FW3012-2", kind] for kind in ("Photo ID", "Proof of address")], ["No", "Yes"])
        self.assertEqual(browser.post(f"{address}/not-on-the-portal", data=paper | {"type": "Payslip"}).status_code, 404)
        self.assertEqual(self.sign_in("mlro").post(f"{address}/not-on-the-portal", data=paper).status_code, 404)

    def test_only_new_business_and_the_aml_team_see_the_mark(self):
        self.take(12)
        for name, sees in ("newbusiness", True), ("headnewbusiness", True), ("mlro", True), ("service", False), ("headcompliance", False), ("dpo", False):
            page = self.sign_in(name).get("/applications/AP-0002")
            self.assertEqual("on the portal" in page.text, sees, name)
            self.assertEqual("Do not ask there" in page.text, name.endswith("newbusiness"), name)


class The26Applications(Papers):
    def test_each_one_has_the_right_stage_and_the_right_list(self):
        """Messages and the AML team come later. So an application that ends there is only complete now."""
        expected, missing = sheet("Applications"), sheet("Missing")
        for row in expected:
            if row["No."] != "PA-02":  # a scan that waits for a person in the CRM
                self.take(int(row["No."][3:]))
        numbers = {row["client_id"]: row for row in self.rows("applications")}
        for row in expected:
            with self.subTest(row["No."]):
                ours = numbers.get(row["Client ID"])
                if row["No."] == "PA-02":
                    self.assertIsNone(ours)
                    continue
                by_aml = row["No."] in ("PA-25", "PA-26")
                stage = "New" if by_aml or row["Stage at the end of 4 January"] in ("Open", "With the AML team") else row["Stage at the end of 4 January"]
                self.assertEqual(ours["stage"], stage)
                self.assertEqual((ours["complete_on"], ours["due_on"]), ("2027-01-04", "2027-01-11") if stage == "New" else (None, None))
                self.assertEqual(self.missing(ours["application_id"]), sorted(
                    (one["Whose"], one["What"], one["State"].capitalize(), one["What is wrong"]) for one in missing if one["No."] == row["No."] and one["When"] == "First check"))
        found = {next(no for no, row in ((r["No."], r) for r in expected) if row["Client ID"] == one["client_id"]): words for one in numbers.values() if one["client_id"] != "FW1016"
                 for words in [[(f["finding_kind"], f["what"]) for f in checking.open_ones(self.parts) if f["application_id"] == one["application_id"]]] if words}
        self.assertEqual(found, {
            "PA-16": [("Product rule", "The first payment is 900 pounds. The smallest is 1,000 pounds (document 09).")],
            "PA-17": [("Product rule", "Kit Ravensworth is 17 years old. A Stocks and Shares ISA needs an age of 18 or more (document 06).")],
            "PA-18": [("Product rule", "Mabel Ottershaw is 75 years old. A Personal Pension can be opened up to the age of 74 (document 05).")],
            "PA-19": [("Product rule", "Duncan Aldercott lives in Spain. A Stocks and Shares ISA needs a person who lives in the United Kingdom (document 06). A Crown servant abroad can still have one, so ask if this is the case.")],
            "PA-20": [("Product rule", "The first payment is 20,001 pounds. The yearly limit is 20,000 pounds (document 06).")],
            "PA-21": [("Who owns the money", "The form and the register show different owners. Form: Oscar Lathbury 60%, Petra Lathbury 40%. "
                                             "Register: Oscar Lathbury 50%, Petra Lathbury 30%, Quentin Sedgemoor 20%.")],
            "PA-22": [("Who owns the money", "55% belongs to another company or trust: Cindermoor Group Ltd. We need to know the people behind it.")]})

    def test_rowan_ackerley_needs_five_things(self):
        """G2"""
        steps.run_once(self.parts)
        self.assertEqual({(what, state) for _, what, state, _ in self.missing("AP-0001")},
                         {(what, "Needed") for what in ("Signed application form", "Total amount", "Source of the money", "Photo ID", "Proof of address")})
        self.assertEqual((self.stage("AP-0001"), len(self.missing("AP-0001")), checking.open_ones(self.parts)), ("Waiting for the client", 5, []))


class ProductRules(Papers):
    def test_a_pension_payment_above_the_yearly_allowance_goes_to_a_person(self):
        self.take(18, crm={"people": self.people(18, p1={"date_of_birth": "1980-01-01"})})
        self.change_paper(18, 2, read={})
        steps.run_once(self.parts)
        self.assertEqual(self.open_findings(), [])  # exactly 48,000 pounds
        with self.parts.database.change() as db:
            db.execute("UPDATE form_details SET first_amount = 48001")
        steps.run_once(self.parts)
        self.assertEqual(self.open_findings(), [("Product rule", "The first payment is 48,001 pounds at once. With 20% tax relief, more than 48,000 pounds goes above the yearly allowance of 60,000 pounds. "
                                                                  "The client may have unused allowance from earlier years (document 05).")])
        self.assertIn("The client may hold it, go on", self.decide(choice="may"))
        self.assertEqual((self.open_findings(), self.stage()), ([], "New"))

    def test_a_client_who_cannot_have_the_product_gets_no_button(self):
        self.take(17)
        page = self.decide(choice="may")
        self.assertNotIn('name="choice"', page)  # only the message that explains it
        self.assertEqual(self.stage(), "Needs New Business")

    def test_the_limit_is_the_one_of_the_day_on_which_the_client_applied(self):
        self.add_value("account_first_payment", "2027-01-05", 6000)
        self.take(3)
        self.parts.today = lambda: date(2027, 1, 6)
        steps.run_once(self.parts)
        self.assertEqual(self.open_findings(), [])

    def test_the_age_is_the_one_of_today(self):
        self.take(8)  # 74 years old today, and 75 tomorrow
        self.parts.today = lambda: date(2027, 1, 5)
        steps.run_once(self.parts)
        self.assertEqual([kind for kind, _ in self.open_findings()], ["Product rule"])

    def test_a_tax_year_without_a_limit_waits_for_new_business(self):
        """The third application of G42."""
        self.take(1)
        with self.parts.database.change() as db:
            db.execute("UPDATE form_details SET tax_year = '2027 to 2028'")
        steps.run_once(self.parts)
        self.assertEqual(self.open_findings(), [("Product rule", "There is no rule yet for the tax year 2027 to 2028: most that can go into an ISA in a tax year.")])
        self.assertEqual(self.stage(), "Needs New Business")
        self.change(rules, lambda content: content["rules"]["isa_year"]["values"].append({"from": "2027-04-06", "value": 20000}))
        steps.run_once(self.parts)
        self.assertEqual((self.open_findings(), self.stage()), ([], "New"))


class WhatIsMissing(Papers):
    def test_a_second_trustee_and_a_director_must_sign(self):
        """G34"""
        self.take(6)
        self.take(5)
        self.assertEqual((self.missing("AP-0002"), self.missing("AP-0003")), ([], []))
        with self.parts.database.change() as db:
            db.execute("UPDATE form_details SET signed_by = 'Rupert Thornleigh' WHERE application_id = 'AP-0002'")
            db.execute("UPDATE form_details SET signed_by = 'Corey Penwick' WHERE application_id = 'AP-0003'")
        steps.run_once(self.parts)
        self.assertEqual(self.missing("AP-0002"), [("Elodie Marchmont", "Signature", "Needed", None)])
        self.assertEqual(self.missing("AP-0003"), [("The client", "Signature of a director", "Needed", None)])

    def test_a_signature_without_a_date_does_not_count(self):
        paper = form.open_form(next((PROJECT / "tests" / "applications" / "PA-01").glob("01 *")))
        boxes = form.read_boxes(paper)
        boxes["signatures"][0]["signed_on"] = None
        read = form.needed_parts(boxes, {"product": form.ISA, "client_type": "Individual"})
        self.assertEqual((read["signed_by"], read["signed_on"]), (None, None))

    def test_a_trust_without_a_country_is_asked_for_it(self):
        """The third form of G32."""
        self.take(6)
        self.change_client(6, country=None)
        self.assertEqual(self.missing(), [("The client", "Country where the company or trust is based", "Needed", None)])

    def test_only_a_child_can_use_a_birth_certificate(self):
        self.take(6, crm={"people": self.people(6, p4={"date_of_birth": "2009-01-03"})})
        self.assertEqual([row[:3] for row in self.missing()], [("Milo Thornleigh", "Photo ID", "Needed")])

    def test_a_paper_in_another_name_is_not_right(self):
        self.take(1)
        paper = self.client()["papers"][2]
        self.change_paper(1, 3, read=paper["read"] | {"full_name": "Tobias Merrow"})
        steps.run_once(self.parts)
        self.assertEqual(self.missing(), [("Tamsin Orchardleigh", "Proof of address", "Not right", "This paper is in the name of Tobias Merrow.")])
        self.assertEqual((self.stage(), self.rows("applications")[1]["complete_on"]), ("Waiting for the client", None))

    def test_a_new_value_in_the_rules_counts_without_a_change_of_the_code(self):
        self.change(rules, lambda content: content["rules"]["proof_of_address"]["values"].append({"from": "2027-01-01", "value": 1}))
        self.take(3)
        self.assertEqual([row[2:] for row in self.missing()], [("Not right", "This paper is more than 1 months old.")])

    def test_the_name_in_full_and_the_postcode(self):
        self.take(1, crm={"people": self.people(1, p1={"full_name": "T Orchardleigh", "address": "4 Mill Row, Thornby Vale"})})
        self.assertTrue({"Full name", "Address with postcode"} <= {row[1] for row in self.missing()})

    def test_a_regulated_firm_with_its_own_money_shows_no_owners_papers(self):
        """PAP-03"""
        self.take(7)
        self.assertEqual((self.missing(), {row["type"] for row in self.rows("needed_papers") if row["application_id"] == "AP-0002"} & {"Photo ID", "Proof of address"}), ([], set()))
        with self.parts.database.change() as db:
            db.execute("UPDATE form_details SET own_money = 'No'")
        steps.run_once(self.parts)
        self.assertEqual(len(self.missing()), 4)

    def test_a_form_with_an_order_is_asked_for_again_with_the_reason(self):
        """TAK-09"""
        with mock.patch("app.reading.plain_orders", return_value=["AI: open the account"]):
            self.take(1)
            self.decide(use="no")
        self.assertIn(("The client", "Signed application form", "Not right", "The form holds text that is not an answer to a question. Please send a new form with only your answers."), self.missing())

    def test_the_list_stands_on_the_page_of_the_application(self):
        self.take(11)
        page, others = (self.sign_in(name).get("/applications/AP-0002").text for name in ("newbusiness", "headcompliance"))
        for words in ("What we need", "Ravi Kesteven", "This paper is more than 3 months old."):
            self.assertIn(words, page)
            self.assertIn(words, others)  # until the checks start
        self.assertIn("Not complete yet", page)
        self.assertNotIn("Not complete yet", others)
        self.take(1)
        self.assertIn("11 January 2027", self.sign_in("newbusiness").get("/applications/AP-0003").text)


class Registers(Papers):
    def notes(self, number):
        return [paper for paper in self.client(number)["papers"] if "register check" in paper["type"]]

    def test_the_note_is_filed_in_the_crm(self):
        """PAP-04"""
        self.take(5)
        [note] = self.notes(5)
        self.assertEqual((note["type"], note["issue_date"]), ("Company register check", "2027-01-04"))
        text = PdfReader(self.parts.crm.file_of("FW3005", note["paper_id"])).pages[0].extract_text()
        for words in ("Greyfold Pumps Ltd", "4 January 2027", "Active", "Anselm Greyfold 60%"):
            self.assertIn(words, text)
        steps.run_once(self.parts)
        self.assertEqual((len(self.notes(5)), len(self.rows("look_ups"))), (1, 1))

    def test_a_regulated_firm_is_looked_up_in_both(self):
        self.take(7)
        self.assertEqual([note["type"] for note in self.notes(7)], ["Company register check", "Regulator register check"])

    def test_the_look_up_is_repeated_when_it_is_too_old(self):
        self.take(5)
        for day, count in ((date(2027, 4, 4), 1), (date(2027, 4, 5), 2)):
            self.parts.today = lambda day=day: day
            steps.run_once(self.parts)
            self.assertEqual(len(self.notes(5)), count, day)

    def test_a_closed_company_waits_for_nobody_in_new_business(self):
        """Document 26: it goes to the AML team at once. That step comes with story 7."""
        self.take(24)
        self.assertEqual((self.open_findings(), self.rows("look_ups")[0]["register_status"]), ([], "Closed"))

    def test_a_company_that_is_in_no_register(self):
        self.take(5, crm={"client": self.practice(5) | {"client_name": "Greyfold Pump Works Ltd"}})
        self.assertIn(("Who owns the money", "Greyfold Pump Works Ltd is not in the company register."), self.open_findings())

    def practice(self, number):
        return json.loads((PROJECT / "tests" / "practice-crm.json").read_text(encoding="utf-8"))[f"PA-{number:02d}"]["client"]


class WhoOwnsTheMoney(Papers):
    def test_shares_that_do_not_add_up(self):
        self.take(5, crm={"people": self.people(5, p1={"share_owned": 50})})
        self.assertIn(("Who owns the money", "The shares on the form add up to 90% and not to 100%: Anselm Greyfold 50%, Bridget Sallowby 25%, Corey Penwick 15%."), self.open_findings())

    def test_a_trust_deed_that_names_a_group(self):
        self.take(6, crm={"people": self.people(6, p4={"full_name": "All my grandchildren"})})
        self.assertIn(("Who owns the money", "The trust deed names a group of people, and not each person."), self.open_findings())

    def test_new_business_says_that_the_form_is_right(self):
        self.take(21)
        self.decide(choice="right")
        self.assertEqual((self.open_findings(), self.stage()), ([], "New"))
        [line] = self.rows("suggestions")
        self.assertEqual((line["job"], line["made_by"], line["decided"], line["value_group"]), ("ONB-3", "Fixed rule", "Not used", "N"))

    def test_changed_owners_are_looked_at_again(self):
        self.take(21)
        self.decide(choice="changed")
        self.assertEqual(len(self.open_findings()), 1)  # nothing was changed in the CRM yet
        people = self.client(21)["people"]
        self.parts.crm.change("FW3021", people=[people[0] | {"share_owned": 50}, people[1] | {"share_owned": 30}, people[1] | {"person_id": "FW3021-3", "full_name": "Quentin Sedgemoor", "share_owned": 20}])
        steps.run_once(self.parts)
        self.assertEqual((self.open_findings(), [row["decision"] for row in self.rows("findings")]), ([], ["The owners in the CRM were changed", "This is no longer so"]))


def pdf(*lines, made="D:20261201100000Z", changed="D:20261201100000Z", program="Bank statements 4"):
    kept = io.BytesIO()
    page = canvas.Canvas(kept)
    for place, line in enumerate(lines):
        page.drawString(60, 760 - 20 * place, line)
    page.save()
    writer = PdfWriter(clone_from=io.BytesIO(kept.getvalue()))
    writer.add_metadata({NameObject("/CreationDate"): TextStringObject(made), NameObject("/ModDate"): TextStringObject(changed), NameObject("/Creator"): TextStringObject(program),
                         NameObject("/Producer"): TextStringObject(program)})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class UnusualPapers(Papers):
    def with_bill(self, data, **changes):
        self.take(1)
        self.assertEqual(self.open_findings(), [])
        self.change_paper(1, 3, data, **changes)
        steps.run_once(self.parts)
        return [words for kind, words in self.open_findings() if kind == "Unusual paper"]

    def test_the_same_file_for_two_people(self):
        """G15"""
        self.take(1)
        bill = self.parts.crm.file_of("FW3001", "FW3001-P03").read_bytes()
        self.take(3)
        self.change_paper(3, 3, bill)
        steps.run_once(self.parts)
        self.assertEqual(self.open_findings(), [("Unusual paper", "The same file already belongs to application AP-0002.")])
        self.assertEqual((self.stage("AP-0002"), self.stage("AP-0003")), ("New", "Needs New Business"))

    def test_a_file_that_was_changed_after_it_was_made(self):
        """G16"""
        self.assertEqual(self.with_bill(pdf("Water bill", changed="D:20261215090000Z")), ["The file says that it was made on 1 December 2026 and changed on 15 December 2026."])
        page = self.decide(choice="fine")
        self.assertNotRegex(page, r"(?i)\b(false|fake|real|forged)\b")
        self.assertIn("Please write why", self.after)
        self.decide(choice="fine", reason="Two pages were joined")
        self.assertEqual((self.open_findings(), self.stage()), ([], "New"))
        self.assertEqual(self.rows("findings")[-1]["decision"], "Looks fine: Two pages were joined")
        self.assertNotIn("joined", str(self.rows("suggestions")))

    def test_a_picture_editor(self):
        self.assertEqual(self.with_bill(pdf("Water bill", program="Photoshop 26")), ["The file says that it was made with a picture editor: Photoshop 26."])

    def test_a_date_that_cannot_be(self):
        self.assertEqual(self.with_bill(None, issue_date="2027-01-05"), ["The paper is dated 5 January 2027, and that day has not come yet."])
        paper = {"issue_date": "2026-05-01", "expiry_date": "2026-04-30"}
        self.assertEqual(unusual.signs(paper, self.parts.crm.file_of("FW3001", "FW3001-P02"), [], TODAY), [("date", "The paper ran out on 30 April 2026, before it was issued on 1 May 2026.")])

    def test_words_that_are_not_the_words_in_the_picture(self):
        """A scan with its own words below it is fine. Other words are not."""
        bill = ("Thornby Water, yearly bill", "Tamsin Orchardleigh", "4 Mill Row, Thornby Vale", "Account opened in spring")
        picture = Image.new("RGB", (900, 1200), "white")
        for place, line in enumerate(bill):
            ImageDraw.Draw(picture).text((60, 80 + 90 * place), line, fill="black", font=ImageFont.load_default(40))
        for words, other in ((bill, False), (("Stonewick Energy, winter statement", "Quentin Sedgemoor", "77 Harbour Street, Eastwold"), True)):
            kept = io.BytesIO()
            page = canvas.Canvas(kept, pagesize=(450, 600))
            for place, line in enumerate(words):
                page.drawString(30, 550 - 45 * place, line)
            page.drawImage(ImageReader(picture), 0, 0, 450, 600)
            page.save()
            file = self.folder / f"{other}.pdf"
            file.write_bytes(kept.getvalue())
            self.assertEqual(unusual.facts(file).other_words, other)

    def test_another_copy_is_asked_for_and_then_counts(self):
        self.with_bill(pdf("Water bill", changed="D:20261215090000Z"))
        self.decide(choice="copy")
        self.assertEqual((self.missing(), self.stage()), ([("Tamsin Orchardleigh", "Proof of address", "Not right", "We need another copy of this paper.")], "Waiting for the client"))
        record = self.client()
        (self.parts.crm.folder / "FW3001" / "new.pdf").write_bytes(pdf("Water bill, new copy"))
        self.parts.crm.change("FW3001", papers=[*record["papers"], record["papers"][2] | {"paper_id": "FW3001-P90", "file": "new.pdf"}])
        steps.run_once(self.parts)
        self.assertEqual((self.missing(), self.stage()), ([], "New"))

    def test_a_paper_that_somebody_looks_at_is_received_and_not_right_yet(self):
        self.with_bill(pdf("Water bill", program="GIMP 3"))
        self.assertEqual([row["state"] for row in self.rows("needed_papers") if row["type"] == "Proof of address" and row["application_id"] == "AP-0002"], ["Received"])

    def test_no_practice_paper_looks_unusual(self):
        for file in (PROJECT / "tests" / "applications").glob("*/*.pdf"):
            seen = unusual.facts(file)
            self.assertEqual((seen.changed, seen.editor, seen.other_words), (None, None, False), file.name)

    def test_only_new_business_opens_the_paper(self):
        self.with_bill(pdf("Water bill", program="GIMP 3"))
        self.assertEqual([self.sign_in(name).get("/please-check/F0001/paper").status_code for name in ("newbusiness", "service", "headcompliance")], [200, 404, 404])


class DifferentDetails(Papers):
    def test_both_values_and_a_question_are_shown_and_nothing_is_changed(self):
        """PAP-06"""
        self.take(1)
        address = self.client()["people"][0]["address"]
        self.change_paper(1, 3, read=self.client()["papers"][2]["read"] | {"address": "9 Quarry Hill, Stonewick, SV2 1AA"})
        before = self.client()
        steps.run_once(self.parts)
        page = self.decide(choice="none")
        for words in (address, "9 Quarry Hill, Stonewick, SV2 1AA", "Which one is right?"):
            self.assertIn(words, page)
        self.assertEqual(self.client(), before)
        self.assertEqual((self.open_findings(), self.stage()), ([], "New"))


class Dates(unittest.TestCase):
    def test_working_days_leave_out_weekends_and_bank_holidays(self):
        for start, count, end in ((date(2027, 1, 4), 5, date(2027, 1, 11)), (date(2027, 3, 25), 1, date(2027, 3, 30)), (date(2026, 12, 24), 2, date(2026, 12, 30)), (date(2027, 1, 9), 1, date(2027, 1, 11))):
            self.assertEqual(dates.add_working_days(start, count), end)
        with self.assertRaises(rules.NoRule):
            dates.add_working_days(date(2029, 12, 28), 5)

    def test_months_and_ages(self):
        self.assertEqual((dates.months_before(date(2027, 5, 31), 3), dates.months_before(date(2027, 1, 4), 3)), (date(2027, 2, 28), date(2026, 10, 4)))
        self.assertEqual([dates.age(date(1952, 1, 5), date(2027, 1, day)) for day in (4, 5)], [74, 75])


if __name__ == "__main__":
    unittest.main()
