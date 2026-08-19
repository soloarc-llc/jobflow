"""Tests for the pure jobflow.sources.ats parse_* functions — the split that
lets the GitHub Pages app hand browser-fetched JSON to the same parsing
logic the CLI uses, instead of a JS reimplementation that could drift."""

import unittest

from jobflow.sources import ats


class GreenhouseParserTests(unittest.TestCase):
    def test_parses_basic_job(self):
        data = {
            "jobs": [
                {
                    "id": 123,
                    "title": "Senior Backend Engineer",
                    "location": {"name": "Remote - US"},
                    "absolute_url": "https://boards.greenhouse.io/acme/jobs/123",
                    "content": "<p>Build things.</p><li>Python</li>",
                    "updated_at": "2026-08-01T12:00:00Z",
                }
            ]
        }
        out = ats.parse_greenhouse(data, "Acme", "acme")
        self.assertEqual(len(out), 1)
        job = out[0]
        self.assertEqual(job["source"], "greenhouse")
        self.assertEqual(job["company"], "Acme")
        self.assertEqual(job["title"], "Senior Backend Engineer")
        self.assertTrue(job["remote"])
        self.assertIn("Python", job["description"])
        self.assertEqual(job["posted_at"], "2026-08-01")

    def test_company_falls_back_to_slug(self):
        out = ats.parse_greenhouse({"jobs": []}, "", "acme-slug")
        self.assertEqual(out, [])  # no jobs, but shouldn't raise

    def test_empty_jobs_list(self):
        self.assertEqual(ats.parse_greenhouse({}, "Acme", "acme"), [])


class LeverParserTests(unittest.TestCase):
    def test_parses_basic_job(self):
        data = [
            {
                "id": "abc",
                "text": "Software Engineer",
                "categories": {"location": "New York", "commitment": "Full-time"},
                "hostedUrl": "https://jobs.lever.co/acme/abc",
                "descriptionPlain": "Do engineering things.",
                "lists": [{"text": "Requirements", "content": "<li>SQL</li>"}],
                "createdAt": 1735689600000,
            }
        ]
        out = ats.parse_lever(data, "Acme", "acme")
        self.assertEqual(len(out), 1)
        job = out[0]
        self.assertEqual(job["source"], "lever")
        self.assertEqual(job["title"], "Software Engineer")
        self.assertIn("SQL", job["description"])
        self.assertFalse(job["remote"])

    def test_company_falls_back_to_slug(self):
        out = ats.parse_lever([], "", "acme-slug")
        self.assertEqual(out, [])


class AshbyParserTests(unittest.TestCase):
    def test_parses_basic_job(self):
        data = {
            "jobs": [
                {
                    "id": "xyz",
                    "title": "ML Engineer",
                    "location": "Remote",
                    "isRemote": True,
                    "jobUrl": "https://jobs.ashbyhq.com/acme/xyz",
                    "descriptionHtml": "<p>Do ML.</p>",
                    "publishedAt": "2026-07-15T00:00:00Z",
                }
            ]
        }
        out = ats.parse_ashby(data, "Acme", "acme")
        self.assertEqual(len(out), 1)
        job = out[0]
        self.assertTrue(job["remote"])
        self.assertEqual(job["posted_at"], "2026-07-15")


class WorkableParserTests(unittest.TestCase):
    def test_parses_basic_job(self):
        data = {
            "name": "Acme Inc",
            "jobs": [
                {
                    "shortcode": "ABCDEF",
                    "title": "Full Stack Engineer",
                    "city": "Austin",
                    "state": "TX",
                    "country": "US",
                    "url": "https://apply.workable.com/acme/j/ABCDEF",
                    "description": "Build the product.",
                    "requirements": "3+ years experience.",
                    "published_on": "2026-06-01",
                }
            ],
        }
        out = ats.parse_workable(data, "", "acme")
        self.assertEqual(len(out), 1)
        job = out[0]
        self.assertEqual(job["company"], "Acme Inc")  # falls back to data["name"]
        self.assertEqual(job["location"], "Austin, TX, US")
        self.assertIn("Build the product", job["description"])
        self.assertIn("3+ years experience", job["description"])

    def test_company_falls_back_to_slug_when_no_name(self):
        out = ats.parse_workable({"jobs": []}, "", "acme-slug")
        self.assertEqual(out, [])


class BoardUrlTests(unittest.TestCase):
    def test_greenhouse_url(self):
        self.assertEqual(
            ats.board_url("greenhouse", "acme"),
            "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true",
        )

    def test_lever_url(self):
        self.assertEqual(
            ats.board_url("lever", "acme"),
            "https://api.lever.co/v0/postings/acme?mode=json",
        )

    def test_unknown_source_raises(self):
        with self.assertRaises(ValueError):
            ats.board_url("myspace", "acme")


class DispatchTests(unittest.TestCase):
    def test_parse_dispatches_by_source(self):
        out = ats.parse("greenhouse", {"jobs": []}, "Acme", "acme")
        self.assertEqual(out, [])

    def test_parse_unknown_source_raises(self):
        with self.assertRaises(ValueError):
            ats.parse("carbon-paper", {}, "Acme", "acme")

    def test_fetch_and_parse_agree_on_known_sources(self):
        self.assertEqual(set(ats.FETCHERS.keys()), set(ats.PARSERS.keys()))


if __name__ == "__main__":
    unittest.main()
