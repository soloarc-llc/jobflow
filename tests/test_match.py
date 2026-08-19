"""Tests for jobflow.match.score_job — the deterministic pre-filter that
decides which jobs are worth spending LLM tokens tailoring for."""

import unittest

from jobflow import match


def profile(**overrides):
    base = {
        "must_have_skills": ["Python", "SQL"],
        "nice_to_have_skills": ["Kubernetes"],
        "dealbreakers": ["security clearance"],
        "target_titles": ["Software Engineer"],
        "seniority_level": 2,
        "prefer_remote": True,
    }
    base.update(overrides)
    return base


class ScoreJobTests(unittest.TestCase):
    def test_dealbreaker_forces_zero(self):
        job = {"title": "Software Engineer", "description": "requires active security clearance"}
        score, reasons = match.score_job(job, profile())
        self.assertEqual(score, 0.0)
        self.assertIn("dealbreaker", reasons[0])

    def test_full_must_have_coverage_scores_highly(self):
        job = {
            "title": "Software Engineer",
            "description": "You'll write Python and SQL daily.",
            "remote": True,
        }
        score, _ = match.score_job(job, profile())
        self.assertGreater(score, 70)

    def test_missing_all_must_haves_scores_low(self):
        job = {"title": "Sales Rep", "description": "Loves cold calling.", "remote": False}
        score, _ = match.score_job(job, profile())
        self.assertLess(score, 20)

    def test_title_exact_match_bonus(self):
        job_match = {"title": "Software Engineer", "description": ""}
        job_nomatch = {"title": "Data Analyst", "description": ""}
        score_match, _ = match.score_job(job_match, profile(must_have_skills=[], nice_to_have_skills=[]))
        score_nomatch, _ = match.score_job(job_nomatch, profile(must_have_skills=[], nice_to_have_skills=[]))
        self.assertGreater(score_match, score_nomatch)

    def test_seniority_gap_penalized(self):
        near = {"title": "Software Engineer", "description": ""}
        far = {"title": "Principal Software Engineer", "description": ""}
        p = profile(must_have_skills=[], nice_to_have_skills=[])
        score_near, _ = match.score_job(near, p)
        score_far, reasons_far = match.score_job(far, p)
        self.assertGreater(score_near, score_far)
        self.assertTrue(any("seniority gap" in r for r in reasons_far))

    def test_score_capped_at_100(self):
        job = {
            "title": "Software Engineer",
            "description": "Python SQL Kubernetes " * 5,
            "remote": True,
        }
        score, _ = match.score_job(job, profile())
        self.assertLessEqual(score, 100)


class DetectSeniorityTests(unittest.TestCase):
    def test_default_mid_level(self):
        self.assertEqual(match.detect_seniority("Software Engineer"), 2)

    def test_senior_detected(self):
        self.assertEqual(match.detect_seniority("Senior Software Engineer"), 3)

    def test_staff_detected(self):
        self.assertEqual(match.detect_seniority("Staff Engineer"), 4)


if __name__ == "__main__":
    unittest.main()
