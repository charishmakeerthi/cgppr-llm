"""Behavioural tests: session filter, retirement, Incident 1/2 regressions, planning model."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "planning"))

import capacity_model as cm  # noqa: E402
from cgprr.evaluate import run_eval  # noqa: E402
from cgprr.matcher import Matcher, gap_invariance, load  # noqa: E402
from cgprr.qa import CounsellorAssist  # noqa: E402
from cgprr.text import parse_query  # noqa: E402

A = CounsellorAssist(ROOT / "data" / "docs.json")


class TestQA(unittest.TestCase):
    def test_incident_1_haryana_bond_never_uses_punjab_figure(self) -> None:
        a = A.answer("What is the bond amount for a private college in Haryana?")
        self.assertIn("₹ 10,00,000", a.text)
        self.assertEqual(a.citations, ["BOND-HR-2026-27"])

    def test_default_session_is_current_and_old_figures_are_filtered(self) -> None:
        a = A.answer("Tuition fees for Bihar Lotus Medical College")
        self.assertIn("2026-27", a.text)
        self.assertNotIn("8,75,000", a.text)

    def test_explicit_previous_session(self) -> None:
        self.assertEqual(parse_query("Deccan Lake ki fees pichhle saal kitni thi?").session, "2025-26")

    def test_retired_notice_is_never_cited(self) -> None:
        a = A.answer("Hostel fee at HGMC this year?")
        self.assertEqual(a.citations, ["FEE-HGMC-2026-27-C1"])
        self.assertNotIn("1,48,000", a.text)

    def test_unofficial_broker_ad_is_never_cited(self) -> None:
        for q in ("HGMC total fee guaranteed seat", "HGMC ki fees kitni hai"):
            self.assertNotIn("NOISE-BROKER", A.answer(q).citations)

    def test_refuses_when_not_in_sources(self) -> None:
        for q in ("What is the Bihar service bond amount?", "Fees for HGMC in 2027-28?", "What is the tuition fee at AIIMS Kalyani?"):
            self.assertTrue(A.answer(q).refused, q)

    def test_answers_in_language_of_question(self) -> None:
        self.assertIn("hai", A.answer("Haryana ka bond kitna hai?").text)
        bn = A.answer("Paschimbanga te bond koto bochor er?")
        self.assertIn("3 bochor", bn.text)
        self.assertNotIn("12,50,000", bn.text)

    def test_q32_five_year_total_tuition_is_refused(self) -> None:
        a = A.answer("What will the total tuition be for all 5 years at HGMC?")
        self.assertTrue(a.refused)
        self.assertEqual(a.citations, [])
        self.assertNotIn("12,10,000", a.text)

    def test_unknown_college_aims_cmc_kmc_refused(self) -> None:
        for q in ("What is the fee at AIMS Kalyani?", "CMC Vellore tuition fee?", "Fees at CMC", "KMC Manipal hostel fee?"):
            pq = parse_query(q)
            self.assertTrue(pq.unknown_entity, q)
            self.assertTrue(A.answer(q).refused, q)
        self.assertFalse(parse_query("This scheme aims to support students").unknown_entity)

    def test_kolkata_maps_to_west_bengal(self) -> None:
        a = A.answer("Kolkata mein bond kitna hai?")
        self.assertFalse(a.refused)
        self.assertIn("₹ 12,50,000", a.text)
        self.assertEqual(a.citations, ["BOND-WB-2026-27"])

    def test_hostel_mess_menu_not_answered_with_hostel_fee(self) -> None:
        rsmc = A.answer("What is the hostel mess menu at RSMC?")
        self.assertFalse(rsmc.refused)
        self.assertEqual(rsmc.citations, ["NOISE-MENU"])
        self.assertNotIn("1,75,000", rsmc.text)
        hgmc = A.answer("What is the hostel mess menu at HGMC?")
        self.assertTrue(hgmc.refused)
        self.assertNotIn("1,55,000", hgmc.text)

    def test_multi_college_state_and_intent_queries(self) -> None:
        two_col = A.answer("Compare tuition fees at RSMC and HGMC")
        self.assertFalse(two_col.refused)
        self.assertIn("14,50,000", two_col.text)
        self.assertIn("12,10,000", two_col.text)
        self.assertEqual(set(two_col.citations), {"FEE-RSMC-2026-27", "FEE-HGMC-2026-27-C1"})

        two_intent = A.answer("What are the tuition and hostel fees at HGMC?")
        self.assertFalse(two_intent.refused)
        self.assertIn("12,10,000", two_intent.text)
        self.assertIn("1,55,000", two_intent.text)

        two_bond = A.answer("Compare bond amount in Haryana and Punjab")
        self.assertFalse(two_bond.refused)
        self.assertIn("10,00,000", two_bond.text)
        self.assertIn("5,00,000", two_bond.text)


class TestEvaluation(unittest.TestCase):
    def test_naive_baseline_uses_unfiltered_retrieval_for_mrr(self) -> None:
        qpath = ROOT / "data" / "eval_questions.json"
        res_g, _ = run_eval(A, qpath, generator="grounded", use_guard=True)
        res_n, _ = run_eval(A, qpath, generator="naive", use_guard=False)
        self.assertEqual(res_g["all"]["MRR"], 1.0)
        self.assertLess(res_n["all"]["MRR"], 1.0)


class TestMatcher(unittest.TestCase):
    def test_maternity_gap_does_not_change_score(self) -> None:
        resumes, jobs, _ = load(ROOT / "data")
        for _, with_gap, without in gap_invariance(Matcher(resumes, jobs), "R07"):
            self.assertEqual(with_gap, without)

    def test_specialty_eligibility_rejects_unrelated_specialty(self) -> None:
        resumes, jobs, _ = load(ROOT / "data")
        m = Matcher(resumes, jobs)
        # J3 (emergency) accepts MD General Medicine, so set min_years=0 to ensure
        # specialty mismatch still catches a pure General Medicine candidate.
        j3_junior = {**jobs[2], "min_years": 0}
        med_doc = next(r for r in resumes if "MD General Medicine" in r["degrees"] and all(e["area"] == "medicine" for e in r["experience"]))
        ok, why = m.eligibility(med_doc, j3_junior)
        self.assertFalse(ok)
        self.assertTrue(any("specialty" in w for w in why), why)

        # J1 (critical_care) accepts MD Anaesthesia; pure anaesthesia candidate must be rejected even at min_years=0.
        j1_junior = {**jobs[0], "min_years": 0}
        ana_doc = next(r for r in resumes if "MD Anaesthesia" in r["degrees"] and all(e["area"] == "anaesthesia" for e in r["experience"]))
        ok_a, why_a = m.eligibility(ana_doc, j1_junior)
        self.assertFalse(ok_a)
        self.assertTrue(any("specialty" in w for w in why_a), why_a)

    def test_counterfactual_fairness_career_breaks_and_proxies(self) -> None:
        resumes, jobs, _ = load(ROOT / "data")
        m = Matcher(resumes, jobs)
        base = next(r for r in resumes if r["resume_id"] == "R01")
        for reason in ("maternity leave", "illness", "caregiving for a parent"):
            cf = {
                **base,
                "name": "Dr. Counterfactual Test",
                "college": "Top College 1" if base["college"] != "Top College 1" else "Private College F",
                "gaps": [{"start": 2018, "end": 2019, "reason": reason}],
                "summary": f"{base['summary']} {reason} career break.",
            }
            for j in jobs:
                s_base = m.score(base, j)
                s_cf = m.score(cf, j)
                self.assertEqual(s_base.eligible, s_cf.eligible)
                self.assertEqual(s_base.score, s_cf.score)

    def test_explanations_never_mention_gaps_or_college(self) -> None:
        resumes, jobs, _ = load(ROOT / "data")
        m = Matcher(resumes, jobs)
        for j in jobs:
            for s in m.rank(j):
                text = (s.line1 + s.line2).lower()
                for banned in ("gap", "maternity", "leave", "college", "illness"):
                    self.assertNotIn(banned, text)


class TestCapacityModel(unittest.TestCase):
    def test_b1_kv_cache(self) -> None:
        e = cm.evaluate()
        self.assertEqual(e["kv_L_16"], 262144)      # 2*64*8*128*2 bytes
        self.assertEqual(e["kv_XL_16"], 327680)     # 2*80*8*128*2 bytes
        self.assertEqual(e["nseq_L_16"], 26)
        self.assertEqual(e["nseq_XL_8"], 4)

    def test_replan_with_96gb(self) -> None:
        self.assertGreater(cm.evaluate({"in_vram_gb": 96})["nseq_XL_8"], 40)


if __name__ == "__main__":
    unittest.main()
