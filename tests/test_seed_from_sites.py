#!/usr/bin/env python3
"""Tests for seed_from_sites.py — all fixtures are tiny and invented."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import seed_from_sites as s  # noqa: E402


class TitleFileTests(unittest.TestCase):
    def test_parse_full_and_minimal_lines(self):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".txt", delete=False) as f:
            f.write("# a comment line\n")
            f.write("2025-01-06 | A Proper Title Here | https://example.com/x\n")
            f.write("A Title With No Date\n")
            f.write("unknown | Another Title Entirely\n")
            f.write("\n")
            path = f.name
        try:
            entries = s.read_title_file(path)
        finally:
            os.unlink(path)
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0],
                         ("2025-01-06", "A Proper Title Here",
                          "https://example.com/x"))
        self.assertEqual(entries[1], (None, "A Title With No Date", None))
        self.assertEqual(entries[2], (None, "Another Title Entirely", None))


class NormalizeTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(s.normalize("Hello,  World! It's 2025."),
                         "hello world it s 2025")

    def test_keywords_drop_stopwords(self):
        self.assertEqual(
            s.keywords_from_title("Why the Fox and the Hound"),
            ["fox", "hound"])

    def test_jaccard(self):
        self.assertEqual(s.jaccard({"a", "b"}, {"a", "b"}), 1.0)
        self.assertEqual(s.jaccard({"a"}, {"b"}), 0.0)
        self.assertAlmostEqual(s.jaccard({"a", "b"}, {"b", "c"}), 1 / 3)


class MergeTests(unittest.TestCase):
    def test_exact_dedupe_and_counts(self):
        log = {"topics": []}
        entries = [("2025-01-01", "First Post About Things", None),
                   ("2025-01-02", "Second Post About Stuff", None)]
        added, skipped = s.merge(log, entries, "blog")
        self.assertEqual((added, skipped), (2, 0))
        # Same titles again (case/punctuation differ, normalised same):
        entries2 = [(None, "first post about things!", None),
                    (None, "A Brand New Topic Entirely", None)]
        added, skipped = s.merge(log, entries2, "blog")
        self.assertEqual((added, skipped), (1, 1))
        self.assertEqual(len(log["topics"]), 3)
        self.assertTrue(all(t["source"] == "site" for t in log["topics"]))
        self.assertTrue(all(t["kind"] == "blog" for t in log["topics"]))

    def test_near_duplicates_kept_by_default(self):
        log = {"topics": []}
        s.merge(log, [(None, "Python Virtual Environments Explained", None)],
                "blog")
        added, skipped = s.merge(
            log, [(None, "Python Virtual Environments in Practice", None)],
            "blog")
        self.assertEqual((added, skipped), (1, 0))

    def test_fuzzy_skips_near_duplicates(self):
        log = {"topics": []}
        s.merge(log, [(None, "Python Virtual Environments Explained", None)],
                "blog")
        added, skipped = s.merge(
            log, [(None, "Python Virtual Environments in Practice", None)],
            "blog", fuzzy=True)
        self.assertEqual((added, skipped), (0, 1))

    def test_url_recorded_when_present(self):
        log = {"topics": []}
        s.merge(log, [("2025-01-01", "A Post With a Link",
                       "https://example.com/a")], "blog")
        self.assertEqual(log["topics"][0]["url"], "https://example.com/a")


class ScrapeParseTests(unittest.TestCase):
    BLOG_HTML = """
    <html><body><main>
      <article><h2><a href="/a">A Long Enough Blog Post Title</a></h2></article>
      <article><h2><a href="/b">Another Long Enough Post Title</a></h2></article>
      <a href="/nav">Nav</a>
    </main></body></html>
    """

    def test_parse_blog_titles(self):
        entries = s.parse_blog_titles(self.BLOG_HTML)
        titles = [t for _, t, _ in entries]
        self.assertIn("A Long Enough Blog Post Title", titles)
        self.assertIn("Another Long Enough Post Title", titles)
        self.assertNotIn("Nav", titles)

    def test_parse_youtube_titles(self):
        page = ('{"videoRenderer":{"videoId":"abc123","title":'
                '{"runs":[{"text":"My Great Video Title"}]}}}')
        entries = s.parse_youtube_titles(page)
        self.assertEqual([t for _, t, _ in entries],
                         ["My Great Video Title"])


class LogPathTests(unittest.TestCase):
    def test_missing_log_loads_empty(self):
        with tempfile.TemporaryDirectory() as d:
            log = s.load_log(Path(d) / "nope.json")
        self.assertEqual(log, {"topics": []})

    def test_cli_end_to_end_and_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            titles = Path(d) / "titles.txt"
            titles.write_text(
                "2025-02-01 | An End to End Test Post\n"
                "2025-02-02 | Another End to End Post\n")
            log_path = Path(d) / "topics-log.json"
            argv = sys.argv
            try:
                sys.argv = ["seed_from_sites.py", "--blog-file", str(titles),
                            "--log", str(log_path)]
                self.assertEqual(s.main(), 0)
                sys.argv = ["seed_from_sites.py", "--blog-file", str(titles),
                            "--log", str(log_path)]
                self.assertEqual(s.main(), 0)  # second run adds nothing
            finally:
                sys.argv = argv
            log = json.loads(log_path.read_text())
            self.assertEqual(len(log["topics"]), 2)
            self.assertEqual(len(log["merged_sites"]), 2)
            self.assertEqual(log["merged_sites"][1]["skipped"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
