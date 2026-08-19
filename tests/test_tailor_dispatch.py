"""Tests for the tailor.tailor()/cover_letter() dispatch: rule-based by
default, LLM only when the user explicitly opts in via LLM_PROVIDER. A stray
OPENAI_API_KEY/ANTHROPIC_API_KEY sitting in the environment must never be
enough on its own to start making paid API calls."""

import unittest
from unittest import mock

from jobflow import tailor

MASTER = {
    "contact": {"name": "Jamie Doe"},
    "summary": "Engineer.",
    "skills": ["Python"],
    "experience": [],
    "projects": [],
    "education": [],
}
JOB = {"company": "Initech", "title": "Engineer", "description": "Python role."}


class DispatchTests(unittest.TestCase):
    def test_defaults_to_rule_based_with_no_env_at_all(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            data = tailor.tailor(MASTER, JOB)
        self.assertEqual(data["_mode"], "rule-based")

    def test_stray_api_key_alone_does_not_trigger_llm(self):
        # A leftover OPENAI_API_KEY from some other project shouldn't make
        # jobflow start spending the user's money without explicit opt-in.
        env = {"OPENAI_API_KEY": "sk-leftover-from-another-project"}
        with mock.patch.dict("os.environ", env, clear=True):
            data = tailor.tailor(MASTER, JOB)
        self.assertEqual(data["_mode"], "rule-based")

    def test_explicit_opt_in_without_key_raises_clear_error(self):
        env = {"LLM_PROVIDER": "openai"}
        with mock.patch.dict("os.environ", env, clear=True):
            with self.assertRaises(RuntimeError) as ctx:
                tailor.tailor(MASTER, JOB)
        self.assertIn("OPENAI_API_KEY", str(ctx.exception))

    def test_explicit_anthropic_opt_in_without_key_raises_clear_error(self):
        env = {"LLM_PROVIDER": "anthropic"}
        with mock.patch.dict("os.environ", env, clear=True):
            with self.assertRaises(RuntimeError) as ctx:
                tailor.tailor(MASTER, JOB)
        self.assertIn("ANTHROPIC_API_KEY", str(ctx.exception))

    def test_cover_letter_defaults_to_rule_based(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            data = tailor.tailor(MASTER, JOB)
            letter = tailor.cover_letter(data, JOB)
        self.assertTrue(letter.strip())


if __name__ == "__main__":
    unittest.main()
