"""One command for everything:   python run_demo.py

1. unit tests  2. Counsellor Assist demo  3. E2 evaluation table (+ ablations)
4. Hirrx Match ranking + fairness + gap invariance  5. capacity/cost model.
Outputs are also written to outputs/.
"""
from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "planning"))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from cgprr.evaluate import format_table, run_eval  # noqa: E402
from cgprr.matcher import Matcher, fairness_report, gap_invariance, load, naive_score  # noqa: E402
from cgprr.qa import CounsellorAssist  # noqa: E402
from cgprr.retrieval import HybridRetriever  # noqa: E402

DATA = ROOT / "data"
OUT = ROOT / "outputs"


def banner(t: str) -> None:
    print("\n" + "=" * 78 + f"\n{t}\n" + "=" * 78)


def run_tests() -> bool:
    banner("1. Unit tests")
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    res = unittest.TextTestRunner(verbosity=1, stream=sys.stdout).run(suite)
    return res.wasSuccessful()


def demo_qa(a: CounsellorAssist) -> None:
    banner("2. Counsellor Assist - sample questions")
    for q in [
        "What is the bond amount for a private college in Haryana?",   # Incident 1 replay
        "Hostel fee at HGMC this year?",                               # retired notice vs corrigendum
        "Haryana ka bond kitna hai?",
        "Paschimbanga te bond koto bochor er?",
        "What is the Bihar service bond amount?",                      # unanswerable
    ]:
        ans = a.answer(q)
        print(f"Q: {q}\nA: {ans.text}\n   [{'REFUSED' if ans.refused else 'answered'}; {ans.reason}; top docs {ans.retrieved_docs[:3]}]\n")
    print("Guard demo - an unguarded generator mixing two states' notices (Incident 1):")
    from cgprr.guard import numeric_guard
    bad = "The Haryana bond is ₹ 5,00,000 [BOND-HR-2026-27]."
    g = numeric_guard(bad, {"BOND-HR-2026-27": a.doc_text["BOND-HR-2026-27"]})
    print(f"  draft: {bad}\n  guard: blocked={g.blocked}, unsupported={g.unsupported}")


def eval_all(a: CounsellorAssist) -> str:
    banner("3. Evaluation (40 questions: 22 English, 18 Roman Hindi/Bengali, 9 unanswerable)")
    qpath = DATA / "eval_questions.json"
    res, rows = run_eval(a, qpath)
    t1 = format_table(res, "A. Our pipeline: hybrid retrieval + filters + grounded generator + numeric guard")
    res_n, _ = run_eval(a, qpath, generator="naive", use_guard=False)
    t2 = format_table(res_n, "B. Consultant-style baseline: no metadata filters, unguarded generator")
    res_g, _ = run_eval(a, qpath, generator="naive", use_guard=True)
    t3 = format_table(res_g, "C. Same baseline + numeric guard only")
    abl = ["D. Retrieval ablation (C2): recall@5 / MRR on answerable questions",
           f"{'retriever':<34}{'English':>16}{'Roman hi/bn':>16}"]
    for name, kw in [("BM25 only, no lexicon", {"lexicon": False, "mode": "bm25"}),
                     ("BM25 + Roman lexicon", {"lexicon": True, "mode": "bm25"}),
                     ("Dense (char-LSA) only", {"lexicon": True, "mode": "dense"}),
                     ("Hybrid RRF + metadata re-rank", {"lexicon": True, "mode": "hybrid"})]:
        a.retriever = HybridRetriever(a.chunks, **kw)
        r, _ = run_eval(a, qpath)
        abl.append(f"{name:<34}{r['English']['recall@5']:>8.2f} / {r['English']['MRR']:<5.2f}{r['Roman hi/bn']['recall@5']:>8.2f} / {r['Roman hi/bn']['MRR']:<5.2f}")
    a.retriever = HybridRetriever(a.chunks)
    fails = ["E. Questions the pipeline still gets wrong:"]
    from cgprr.numbers import number_values
    for r in rows:
        wrong = (not r.ans.refused) != r.answerable or (
            not r.ans.refused and r.expect and not number_values(r.expect) <= number_values(r.ans.text))
        if wrong:
            fails.append(f"  {r.qid} [{r.lang}] {'answered' if not r.ans.refused else 'refused'}: {r.ans.text}")
    if len(fails) == 1:
        fails.append("  none")
    text = "\n\n".join([t1, t2, t3, "\n".join(abl), "\n".join(fails)])
    print(text)
    return text


def hirrx() -> str:
    banner("4. Hirrx Match - ranking, explanations, fairness, gap invariance")
    resumes, jobs, audit = load(DATA)
    m = Matcher(resumes, jobs)
    lines: list[str] = []
    for j in jobs:
        lines.append(f"\n{j['job_id']} {j['title']} ({j['city']})")
        for i, s in enumerate(m.rank(j), 1):
            lines.append(f"  {i:>2}. {s.resume_id}  {s.score:5.1f}  {s.line1}\n                {s.line2}")
    full = "\n".join(lines)
    print(_top(full, 5))

    ours = fairness_report(lambda j: [s.resume_id for s in m.rank(j)], resumes, jobs, audit)
    with_college = [{**r, "_college_top": audit[r["resume_id"]]["college_top12"]} for r in resumes]
    naive = fairness_report(lambda j: [r["resume_id"] for r in sorted(with_college, key=lambda r: -naive_score(r, j))], resumes, jobs, audit)
    rep = ["\nFairness report (top-10 selection rate pooled over 5 jobs; synthetic audit attribute, never shown to the ranker)",
           f"{'ranker':<34}{'group A':>9}{'group B':>9}{'ratio':>7}{'<0.8?':>7}{'top-college':>13}{'other':>8}{'ratio':>7}"]
    for name, f in (("Ours (gap- and college-blind)", ours), ("Pilot-style (gap penalty, college)", naive)):
        rep.append(f"{name:<34}{f['rate_A']:>9.2f}{f['rate_B']:>9.2f}{f['ratio']:>7.2f}{'FLAG' if f['flag'] else 'ok':>7}"
                   f"{f['rate_top_college']:>13.2f}{f['rate_other_college']:>8.2f}{f['college_ratio']:>7.2f}")
    rep.append("Note: 30 resumes x 5 jobs is far too small for a significance test; this shows the mechanism, not a result.")
    rep.append("\nGap invariance - R07: 11 yrs ICU, one-year gap labelled 'maternity leave' (Incident 2):")
    for jid, with_gap, no_gap in gap_invariance(m, "R07"):
        rep.append(f"  {jid}: score with gap {with_gap:6.2f} | gap removed {no_gap:6.2f} | {'IDENTICAL' if with_gap == no_gap else 'DIFFERENT'}")
    r07 = next(s for s in m.rank(jobs[0]) if s.resume_id == "R07")
    rank07 = [s.resume_id for s in m.rank(jobs[0])].index("R07") + 1
    rep.append(f"  R07 on J1 ranks #{rank07}: {r07.line1} / {r07.line2}")
    print("\n".join(rep))
    return full + "\n" + "\n".join(rep)


def _top(full: str, n: int) -> str:
    out, count = [], 0
    for line in full.splitlines():
        if line and not line.startswith(" "):
            out.append(line)
            count = 0
        elif line.strip() and line.strip().split(".")[0].isdigit():
            count += 1
            if count <= n:
                out.append(line)
        elif count <= n:
            out.append(line)
    return "\n".join(out) + f"\n  (top {n} shown; full ranking in outputs/hirrx_rankings.txt)"


def capacity() -> str:
    banner("5. Capacity and cost model (planning/capacity_model.py)")
    import capacity_model as cm
    buf = io.StringIO()
    with redirect_stdout(buf):
        cm.main([])
    print(buf.getvalue())
    return buf.getvalue()


def main() -> int:
    OUT.mkdir(exist_ok=True)
    ok = run_tests()
    a = CounsellorAssist(DATA / "docs.json")
    demo_qa(a)
    (OUT / "eval_report.txt").write_text(eval_all(a), encoding="utf-8")
    (OUT / "hirrx_rankings.txt").write_text(hirrx(), encoding="utf-8")
    (OUT / "capacity_summary.txt").write_text(capacity(), encoding="utf-8")
    banner("Done. Tests " + ("PASSED" if ok else "FAILED") + "; reports in outputs/")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
