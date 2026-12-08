"""Run with:  python -m unittest -v"""

import json
import unittest
from pathlib import Path

from checker import check, split_sentences

HERE = Path(__file__).parent
POLICY = (HERE / "examples" / "policy.txt").read_text(encoding="utf-8")
CASES = json.loads((HERE / "examples" / "cases.json").read_text(encoding="utf-8"))


class ExampleCases(unittest.TestCase):
    def test_cases(self):
        for case in CASES:
            with self.subTest(case=case["name"]):
                report = check(POLICY, case["answer"], case.get("required_facts"))
                got = [c.verdict for c in report.claims]
                self.assertEqual(got, case["expected_claims"], f"claim verdicts for {case['name']}")
                self.assertEqual(report.overall, case["expected_overall"])
                self.assertEqual(report.missing_facts, case.get("expected_missing", []))


class KnownLimitations(unittest.TestCase):
    """These document where the checker is wrong. They pass when the wrong behaviour is present,
    so if a change fixes one, this test fails and the README note should be updated."""

    def test_paraphrase_without_shared_words_is_missed(self):
        # "money back" is a fair paraphrase of "full refund", but the words barely overlap.
        report = check(POLICY, "If the box is still sealed you have a month to get your cash back.")
        self.assertNotEqual(report.claims[0].verdict, "supported")

    def test_opened_vs_unopened_slips_through(self):
        # Wrong: opened items get 14 days and store credit. But 7 of the claim's 8 content
        # words appear in the "unopened ... 30 days ... full refund" sentence, so it passes.
        report = check(POLICY, "Opened items can be returned within 30 days for a full refund.")
        self.assertEqual(report.claims[0].verdict, "supported")


class Splitting(unittest.TestCase):
    def test_splits_sentences_bullets_and_semicolons(self):
        text = "- First point.\n- Second point; third point! Fourth?"
        self.assertEqual(split_sentences(text),
                         ["First point.", "Second point", "third point!", "Fourth?"])


if __name__ == "__main__":
    unittest.main()
