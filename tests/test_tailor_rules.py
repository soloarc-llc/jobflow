"""Tests for jobflow.tailor_rules — the zero-API-key default tailoring engine.
Since it only ever reorders/copies from the master resume, the main thing
worth testing is that fabrication really is impossible (every value in the
output is traceable to the input) and that relevant content gets promoted."""

import unittest

from jobflow import tailor_rules


def master_resume():
    return {
        "contact": {"name": "Jamie Doe", "email": "jamie@example.com"},
        "summary": "Backend-leaning full stack engineer.",
        "skills": ["Python", "React", "PostgreSQL", "Kubernetes", "Figma"],
        "experience": [
            {
                "company": "Acme Corp",
                "title": "Software Engineer",
                "location": "Remote",
                "start": "2021-01",
                "end": "Present",
                "bullets": [
                    "Designed onboarding email templates in Figma.",
                    "Built a Python REST API serving 2M requests/day on Kubernetes.",
                    "Wrote internal documentation for the support team.",
                ],
            }
        ],
        "projects": [
            {
                "name": "Side Project",
                "bullets": [
                    "Organized a local meetup.",
                    "Built a React dashboard backed by PostgreSQL.",
                ],
            }
        ],
        "education": [
            {"institution": "State University", "degree": "B.S.", "field": "CS", "year": "2020"}
        ],
    }


def job_kubernetes_python():
    return {
        "company": "Initech",
        "title": "Backend Engineer",
        "description": "We need someone strong in Python and Kubernetes to build our API.",
    }


class TailorRulesTests(unittest.TestCase):
    def test_mode_is_rule_based(self):
        data = tailor_rules.tailor(master_resume(), job_kubernetes_python())
        self.assertEqual(data["_mode"], "rule-based")

    def test_no_warnings_ever(self):
        data = tailor_rules.tailor(master_resume(), job_kubernetes_python())
        self.assertEqual(data["_warnings"], [])

    def test_relevant_bullet_promoted_to_top(self):
        data = tailor_rules.tailor(master_resume(), job_kubernetes_python())
        top_bullet = data["experience"][0]["bullets"][0]
        self.assertIn("Kubernetes", top_bullet)

    def test_relevant_skill_promoted_to_top(self):
        data = tailor_rules.tailor(master_resume(), job_kubernetes_python())
        top_two = set(data["skills"][:2])
        self.assertTrue({"Python", "Kubernetes"} <= top_two)

    def test_contact_passes_through_unchanged(self):
        master = master_resume()
        data = tailor_rules.tailor(master, job_kubernetes_python())
        self.assertEqual(data["contact"], master["contact"])

    def test_education_passes_through_unchanged(self):
        master = master_resume()
        data = tailor_rules.tailor(master, job_kubernetes_python())
        self.assertEqual(data["education"], master["education"])

    def test_fabrication_is_structurally_impossible(self):
        """Every skill/company/bullet in the output must trace back to the
        master resume — the rule-based engine has no path to invent content."""
        master = master_resume()
        data = tailor_rules.tailor(master, job_kubernetes_python())

        self.assertEqual(set(data["skills"]), set(master["skills"]))

        master_companies = {e["company"] for e in master["experience"]}
        out_companies = {e["company"] for e in data["experience"]}
        self.assertEqual(out_companies, master_companies)

        master_bullets = {b for e in master["experience"] for b in e["bullets"]}
        out_bullets = {b for e in data["experience"] for b in e["bullets"]}
        self.assertEqual(out_bullets, master_bullets)

    def test_no_keyword_overlap_still_returns_all_content(self):
        job = {"title": "Unrelated Role", "description": "Nothing matches here at all."}
        master = master_resume()
        data = tailor_rules.tailor(master, job)
        self.assertEqual(len(data["skills"]), len(master["skills"]))
        self.assertEqual(
            len(data["experience"][0]["bullets"]), len(master["experience"][0]["bullets"])
        )


class CoverLetterRulesTests(unittest.TestCase):
    def test_returns_nonempty_text(self):
        data = tailor_rules.tailor(master_resume(), job_kubernetes_python())
        letter = tailor_rules.cover_letter(data, job_kubernetes_python())
        self.assertTrue(letter.strip())

    def test_mentions_company_and_title(self):
        job = job_kubernetes_python()
        data = tailor_rules.tailor(master_resume(), job)
        letter = tailor_rules.cover_letter(data, job)
        self.assertIn(job["company"], letter)
        self.assertIn(job["title"], letter)


if __name__ == "__main__":
    unittest.main()
