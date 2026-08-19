"""
Tests for the correctness-critical paths in jobflow.db: dedup key normalization,
the never-resurface-an-applied-job guarantee, and the queue() blocked-company
filter (regression test for a bug where blocked companies weren't excluded
because companies_blocked stores normalized names but jobs.company is raw).
"""

import tempfile
import unittest
from pathlib import Path

from jobflow import db


def make_job(company="Acme", title="Software Engineer", location="Remote",
             remote=True, source="greenhouse", source_job_id="1"):
    return {
        "source": source,
        "source_job_id": source_job_id,
        "company": company,
        "title": title,
        "location": location,
        "remote": remote,
        "url": f"https://example.com/{company}/{source_job_id}",
        "description": "",
        "posted_at": "",
    }


class TempDBTestCase(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test.db"
        db.init(self.db_path)

    def tearDown(self):
        self._tmpdir.cleanup()

    def connect(self):
        return db.connect(self.db_path)


class NormalizationTests(unittest.TestCase):
    def test_norm_title_strips_remote_and_req_noise(self):
        # norm_title strips board noise (remote/hybrid/req numbers of 4+ digits)
        # but deliberately leaves seniority words alone.
        self.assertEqual(
            db.norm_title("Senior Software Engineer (Remote) - R12345"),
            db.norm_title("Senior Software Engineer"),
        )

    def test_norm_title_does_not_collapse_seniority(self):
        self.assertNotEqual(
            db.norm_title("Senior Software Engineer"),
            db.norm_title("Software Engineer"),
        )

    def test_norm_title_strips_job_id_suffix(self):
        self.assertEqual(
            db.norm_title("Backend Engineer - Job ID 98765"),
            db.norm_title("Backend Engineer"),
        )

    def test_make_dedup_key_same_job_across_sources(self):
        # Same req, different ATS, different formatting.
        key_a = db.make_dedup_key("Acme AI", "Senior Software Engineer, ML Platform", "Remote")
        key_b = db.make_dedup_key(
            "acme ai",
            "Senior Software Engineer, ML Platform (Remote) - R12345",
            "Remote",
        )
        self.assertEqual(key_a, key_b)

    def test_make_dedup_key_different_titles_differ(self):
        key_a = db.make_dedup_key("Acme", "Backend Engineer", "Remote")
        key_b = db.make_dedup_key("Acme", "Frontend Engineer", "Remote")
        self.assertNotEqual(key_a, key_b)


class UpsertJobTests(TempDBTestCase):
    def test_first_insert_is_new(self):
        with self.connect() as conn:
            _, is_new = db.upsert_job(conn, make_job())
            self.assertTrue(is_new)

    def test_reposted_job_is_not_new(self):
        with self.connect() as conn:
            id_a, is_new_a = db.upsert_job(conn, make_job(title="Backend Engineer"))
            id_b, is_new_b = db.upsert_job(
                conn, make_job(title="Backend Engineer (Remote) - R12345", source_job_id="2")
            )
            self.assertTrue(is_new_a)
            self.assertFalse(is_new_b)
            self.assertEqual(id_a, id_b)

    def test_reupsert_never_resets_status(self):
        with self.connect() as conn:
            job_id, _ = db.upsert_job(conn, make_job())
            db.set_status(conn, job_id, "applied")
            db.upsert_job(conn, make_job())  # simulate a re-fetch of the same posting
            row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
            self.assertEqual(row["status"], "applied")


class AlreadyAppliedTests(TempDBTestCase):
    def test_false_before_application(self):
        with self.connect() as conn:
            db.upsert_job(conn, make_job())
            self.assertFalse(db.already_applied(conn, "Acme", "Software Engineer", "Remote"))

    def test_true_after_application_even_with_reformatted_title(self):
        with self.connect() as conn:
            job_id, _ = db.upsert_job(conn, make_job())
            db.record_application(conn, job_id, "resume.pdf", "v1")
            self.assertTrue(
                db.already_applied(
                    conn, "acme", "Software Engineer (Remote) - R12345", "remote"
                )
            )


class BlockedCompanyQueueTests(TempDBTestCase):
    """Regression coverage for the queue() filter that used to compare raw
    jobs.company against normalized companies_blocked.company and so never
    excluded anything."""

    def test_unblocked_company_appears_in_queue(self):
        with self.connect() as conn:
            job_id, _ = db.upsert_job(conn, make_job(company="Acme"))
            db.set_score(conn, job_id, 80.0, ["ok"])
            rows = db.queue(conn, status="scored")
            self.assertEqual(len(rows), 1)

    def test_blocked_company_excluded_despite_casing_mismatch(self):
        with self.connect() as conn:
            job_id, _ = db.upsert_job(conn, make_job(company="Acme"))
            db.set_score(conn, job_id, 80.0, ["ok"])
            db.block_company(conn, "ACME")  # normalized differently than stored "Acme"
            rows = db.queue(conn, status="scored")
            self.assertEqual(rows, [])

    def test_min_score_filter(self):
        with self.connect() as conn:
            low_id, _ = db.upsert_job(conn, make_job(company="LowCo", source_job_id="1"))
            high_id, _ = db.upsert_job(conn, make_job(company="HighCo", source_job_id="2"))
            db.set_score(conn, low_id, 20.0, [])
            db.set_score(conn, high_id, 90.0, [])
            rows = db.queue(conn, status="scored", min_score=50.0)
            self.assertEqual([r["company"] for r in rows], ["HighCo"])

    def test_already_applied_job_excluded_from_queue(self):
        # Exercises the "a.id IS NULL" guard directly, independent of the
        # status transition record_application also performs.
        with self.connect() as conn:
            job_id, _ = db.upsert_job(conn, make_job(company="Acme"))
            db.set_score(conn, job_id, 80.0, [])
            db.record_application(conn, job_id, "resume.pdf", "v1")
            db.set_status(conn, job_id, "scored")  # force back so only the join guards
            rows = db.queue(conn, status="scored")
            self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
