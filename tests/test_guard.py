"""Unit tests for the numeric guard and Indian number normalisation."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cgprr.guard import cited_ids, numeric_guard  # noqa: E402
from cgprr.numbers import number_values  # noqa: E402

HR = "Service bond amount for Haryana, session 2026-27: ₹ 10,00,000, payable only if ... Bonded service period: 2 years."
PB = "Service bond amount for Punjab, session 2026-27: ₹ 5,00,000. Bonded service period: 1 years."


class TestNumbers(unittest.TestCase):
    def test_indian_grouping_equals_lakh_words(self) -> None:
        self.assertEqual(number_values("₹ 10,00,000"), number_values("Rs 10 lakh"))
        self.assertEqual(number_values("10 lac"), {"n:1000000"})
        self.assertEqual(number_values("das lakh"), {"n:1000000"})
        self.assertEqual(number_values("1.5 crore"), {"n:15000000"})

    def test_sessions_and_phones_are_atomic(self) -> None:
        self.assertEqual(number_values("session 2026-27"), {"session:2026-27"})
        self.assertEqual(number_values("call 1800-180-5522"), {"phone:18001805522"})

    def test_doc_ids_in_citations_are_not_numbers(self) -> None:
        self.assertEqual(cited_ids("x [BOND-HR-2026-27, FEE-RSMC-2025-26]"), ["BOND-HR-2026-27", "FEE-RSMC-2025-26"])

    def test_extended_indian_word_numbers(self) -> None:
        self.assertEqual(number_values("dosh hajar"), {"n:10000"})
        self.assertEqual(number_values("seven lakh fifty thousand"), {"n:750000"})
        self.assertEqual(number_values("seven lakh fifty thousand"), number_values("₹ 7,50,000"))
        self.assertEqual(number_values("twenty five lakh"), {"n:2500000"})
        self.assertEqual(number_values("twenty-five lakh"), {"n:2500000"})
        self.assertEqual(number_values("fee at two lakh"), {"n:200000"})


class TestGuard(unittest.TestCase):
    def test_supported_number_passes(self) -> None:
        g = numeric_guard("The Haryana bond is ₹ 10,00,000 [BOND-HR-2026-27].", {"BOND-HR-2026-27": HR})
        self.assertTrue(g.ok)
        self.assertFalse(g.blocked)

    def test_same_value_different_format_passes(self) -> None:
        g = numeric_guard("The Haryana bond is Rs 10 lakh [BOND-HR-2026-27].", {"BOND-HR-2026-27": HR})
        self.assertTrue(g.ok)

    def test_incident_1_number_from_other_state_is_blocked(self) -> None:
        # 5 lakh exists in the retrieved set (Punjab) but NOT in the cited Haryana doc
        g = numeric_guard("The Haryana bond is ₹ 5,00,000 [BOND-HR-2026-27].", {"BOND-HR-2026-27": HR, "BOND-PB-2026-27": PB})
        self.assertTrue(g.blocked)
        self.assertEqual(number_values(" ".join(g.unsupported)), {"n:500000"})

    def test_rounded_number_is_blocked(self) -> None:
        g = numeric_guard("About ₹ 12 lakh [BOND-HR-2026-27].", {"BOND-HR-2026-27": HR})
        self.assertTrue(g.blocked)

    def test_rewrite_drops_only_the_bad_sentence(self) -> None:
        ans = "The bond is ₹ 10,00,000 [BOND-HR-2026-27]. Service is 3 years [BOND-HR-2026-27]."
        g = numeric_guard(ans, {"BOND-HR-2026-27": HR})
        self.assertFalse(g.ok)
        self.assertFalse(g.blocked)
        self.assertEqual(g.text, "The bond is ₹ 10,00,000 [BOND-HR-2026-27].")

    def test_citation_to_unretrieved_doc_gives_no_support(self) -> None:
        g = numeric_guard("The bond is ₹ 10,00,000 [BOND-XX-2026-27].", {"BOND-HR-2026-27": HR})
        self.assertTrue(g.blocked)

    def test_uncited_number_is_blocked(self) -> None:
        g = numeric_guard("The bond is ₹ 10,00,000.", {"BOND-HR-2026-27": HR})
        self.assertTrue(g.blocked)

    def test_number_words_are_checked(self) -> None:
        g = numeric_guard("Haryana bond paanch lakh hai [BOND-HR-2026-27].", {"BOND-HR-2026-27": HR})
        self.assertTrue(g.blocked)

    def test_cross_sentence_citation_leakage_is_blocked(self) -> None:
        # 5 lakh is in PB, not HR; citing PB in sentence 2 must not validate HR in sentence 1
        ans = "Haryana bond is ₹ 5,00,000 [BOND-HR-2026-27]. Punjab bond is ₹ 5,00,000 [BOND-PB-2026-27]."
        g = numeric_guard(ans, {"BOND-HR-2026-27": HR, "BOND-PB-2026-27": PB})
        self.assertFalse(g.ok)
        self.assertFalse(g.blocked)
        self.assertEqual(g.text, "Punjab bond is ₹ 5,00,000 [BOND-PB-2026-27].")
        self.assertEqual(g.cited, ["BOND-PB-2026-27"])

    def test_multi_citation_inside_sentence_is_scoped_per_clause(self) -> None:
        ans = "Haryana bond is ₹ 5,00,000 [BOND-HR-2026-27] and Punjab bond is ₹ 10,00,000 [BOND-PB-2026-27]."
        g = numeric_guard(ans, {"BOND-HR-2026-27": HR, "BOND-PB-2026-27": PB})
        self.assertTrue(g.blocked)

    def test_uncited_numerical_sentence_dropped_even_if_another_cites(self) -> None:
        ans = "Haryana bond is ₹ 10,00,000 [BOND-HR-2026-27]. Extra fee is ₹ 10,00,000."
        g = numeric_guard(ans, {"BOND-HR-2026-27": HR})
        self.assertFalse(g.ok)
        self.assertFalse(g.blocked)
        self.assertEqual(g.text, "Haryana bond is ₹ 10,00,000 [BOND-HR-2026-27].")


if __name__ == "__main__":
    unittest.main()
