import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import agentql
from playwright.sync_api import sync_playwright

from self_healing import FIELDS, find_element


class FlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.csv = Path(self.temp.name) / "locators.csv"
        self.html = Path(self.temp.name) / "page.html"
        self.html.write_text('<button id="new" data-testid="save">Save</button>', encoding="utf-8")
        self.url = self.html.as_uri()
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)

    def write(self, rows):
        with self.csv.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(FIELDS)
            writer.writerows(rows)

    def read(self):
        with self.csv.open(newline="", encoding="utf-8") as stream:
            return list(csv.DictReader(stream))

    def find(self):
        return find_element(self.page, self.url, self.csv, "save", "Save button", timeout_ms=100)

    def test_stored_fallback_order_without_prompt(self):
        self.write([(self.url, "save", "css", "#missing"),
                    (self.url, "save", "css", "["),
                    (self.url, "save", "text", "Save")])
        original = self.csv.read_bytes()
        with patch("agentql.wrap") as wrap:
            self.assertEqual(self.find().get_attribute("id"), "new")
            wrap.assert_not_called()
        self.assertEqual(self.csv.read_bytes(), original)

    def test_heal_preserve_other_rows_and_reuse(self):
        other = ("https://other.test", "save", "css", "#other")
        self.write([(self.url, "save", "css", "#old"), other,
                    (self.url, "cancel", "text", "Cancel")])
        wrapped = agentql.wrap(self.page)
        with patch.object(type(wrapped), "get_by_prompt", return_value=self.page.locator("#new")) as prompt:
            self.assertEqual(self.find().inner_text(), "Save")
            prompt.assert_called_once_with("Save button")
        rows = self.read()
        self.assertIn(dict(zip(FIELDS, other)), rows)
        self.assertFalse(any(row["value"] == "#old" for row in rows))
        self.assertGreaterEqual(sum(row["element_name"] == "save" and row["url"] == self.url for row in rows), 2)
        with patch("agentql.wrap") as wrap:
            self.assertEqual(self.find().inner_text(), "Save")
            wrap.assert_not_called()

    def test_missing_csv_and_escaped_attributes(self):
        self.html.write_text('<input id="a&quot;b\\c" placeholder="Email, address">', encoding="utf-8")
        wrapped = agentql.wrap(self.page)
        with patch.object(type(wrapped), "get_by_prompt", return_value=self.page.locator("input")):
            self.find().fill("hello")
        self.assertTrue(self.csv.exists())
        with patch("agentql.wrap") as wrap:
            self.find().fill("again")
            wrap.assert_not_called()

    def test_ambiguous_stored_and_generated_locators_are_rejected(self):
        self.html.write_text('<button id="new">Save</button><button>Save</button>', encoding="utf-8")
        self.write([(self.url, "save", "text", "Save")])
        wrapped = agentql.wrap(self.page)
        with patch.object(type(wrapped), "get_by_prompt", return_value=self.page.locator("#new")) as prompt:
            self.find()
            prompt.assert_called_once()
        self.assertFalse(any(row["kind"] == "text" for row in self.read()))

    def test_failed_prompt_preserves_csv(self):
        self.write([(self.url, "save", "css", "#old")])
        original = self.csv.read_bytes()
        wrapped = agentql.wrap(self.page)
        with patch.object(type(wrapped), "get_by_prompt", return_value=None):
            with self.assertRaises(LookupError):
                self.find()
        self.assertEqual(self.csv.read_bytes(), original)

    def test_no_reusable_attributes_returns_found_without_writing(self):
        self.html.write_text('<input><input>', encoding="utf-8")
        wrapped = agentql.wrap(self.page)
        with patch.object(type(wrapped), "get_by_prompt", return_value=self.page.locator("input").nth(1)):
            with self.assertWarns(UserWarning):
                self.find().fill("found")
        self.assertFalse(self.csv.exists())

    def test_malformed_csv_is_not_overwritten(self):
        self.csv.write_text("wrong,header\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.find()
        self.assertEqual(self.csv.read_text(), "wrong,header\n")


if __name__ == "__main__":
    unittest.main()
