"""Builds the SYNTHETIC data set committed in data/. Every college, figure,
person and rule here is invented for the assignment.

    python data/build_synthetic.py      # rewrites docs.json, resumes.json, jobs.json, ...
"""
from __future__ import annotations

import json
import random
from pathlib import Path

HERE = Path(__file__).parent

# ----------------------------------------------------------------------------
# Counselling documents
# ----------------------------------------------------------------------------
COLLEGES = [
    # code, name, city, state
    ("RSMC", "Rajarhat Synthetic Medical College", "Kolkata", "West Bengal"),
    ("HGMC", "Haryana Greenfield Medical College", "Sonipat", "Haryana"),
    ("PFRMC", "Punjab Five Rivers Medical College", "Jalandhar", "Punjab"),
    ("BLMC", "Bihar Lotus Medical College", "Gaya", "Bihar"),
    ("OSMC", "Odisha Sunrise Medical College", "Cuttack", "Odisha"),
    ("DLMC", "Deccan Lake Medical College", "Pune", "Maharashtra"),
]
# tuition/yr, hostel/yr, caution deposit (one-time, refundable)
FEES = {
    ("RSMC", "2025-26"): ("₹ 13,80,000", "₹ 1,60,000", "₹ 2,00,000"),
    ("RSMC", "2026-27"): ("₹ 14,50,000", "₹ 1,75,000", "₹ 2,00,000"),
    ("HGMC", "2025-26"): ("₹ 11,20,000", "₹ 1,40,000", "₹ 1,00,000"),
    ("HGMC", "2026-27"): ("₹ 12,10,000", "₹ 1,55,000", "₹ 1,00,000"),
    ("PFRMC", "2025-26"): ("₹ 9,60,000", "₹ 1,20,000", "₹ 50,000"),
    ("PFRMC", "2026-27"): ("₹ 10,40,000", "₹ 1,30,000", "₹ 50,000"),
    ("BLMC", "2025-26"): ("₹ 8,75,000", "₹ 95,000", "₹ 75,000"),
    ("BLMC", "2026-27"): ("₹ 9,25,000", "₹ 1,05,000", "₹ 75,000"),
    ("OSMC", "2025-26"): ("₹ 10,10,000", "₹ 1,10,000", "₹ 1,50,000"),
    ("OSMC", "2026-27"): ("₹ 10,90,000", "₹ 1,22,000", "₹ 1,50,000"),
    ("DLMC", "2025-26"): ("₹ 15,30,000", "₹ 2,10,000", "₹ 3,00,000"),
    ("DLMC", "2026-27"): ("₹ 16,20,000", "₹ 2,25,000", "₹ 3,00,000"),
}
BONDS = [
    # doc_id, state, session, amount, years
    ("BOND-HR-2026-27", "Haryana", "2026-27", "₹ 10,00,000", "2"),
    ("BOND-PB-2026-27", "Punjab", "2026-27", "₹ 5,00,000", "1"),
    ("BOND-WB-2026-27", "West Bengal", "2026-27", "₹ 12,50,000", "3"),
    ("BOND-OD-2026-27", "Odisha", "2026-27", "₹ 7,50,000", "2"),
    ("BOND-HR-2025-26", "Haryana", "2025-26", "₹ 8,00,000", "2"),
]


def build_docs() -> list[dict]:
    docs: list[dict] = []
    names = {c: (n, city, st) for c, n, city, st in COLLEGES}
    for (code, session), (tuition, hostel, caution) in FEES.items():
        name, city, state = names[code]
        doc_id = f"FEE-{code}-{session}"
        status = "active"
        superseded_by = None
        # HGMC 2026-27 hostel fee is later revised by a corrigendum (retirement demo)
        if code == "HGMC" and session == "2026-27":
            status, superseded_by = "retired", "FEE-HGMC-2026-27-C1"
            hostel = "₹ 1,48,000"
        docs.append({
            "doc_id": doc_id, "doc_type": "fee_notice", "source_type": "official",
            "issuer": f"{state} State Fee Regulatory Committee (synthetic)",
            "college": code, "state": state, "session": session, "status": status,
            "superseded_by": superseded_by,
            "sections": [
                f"Fee notice for MBBS admission, session {session}, {name} ({code}), {city}, {state}.",
                f"Tuition fee per year (all quotas, session {session}): {tuition}.",
                f"Hostel fee per year including mess (session {session}): {hostel}.",
                f"Caution deposit, one-time and refundable at course completion (session {session}): {caution}.",
            ],
        })
    # corrigendum for HGMC 2026-27
    t, h, c = FEES[("HGMC", "2026-27")]
    docs.append({
        "doc_id": "FEE-HGMC-2026-27-C1", "doc_type": "fee_notice", "source_type": "official",
        "issuer": "Haryana State Fee Regulatory Committee (synthetic)",
        "college": "HGMC", "state": "Haryana", "session": "2026-27", "status": "active",
        "superseded_by": None, "supersedes": "FEE-HGMC-2026-27",
        "sections": [
            "Corrigendum No. 1 to the fee notice for MBBS admission, session 2026-27, Haryana Greenfield Medical College (HGMC), Sonipat, Haryana. This corrigendum replaces the earlier notice in full.",
            f"Tuition fee per year (all quotas, session 2026-27): {t}.",
            f"Hostel fee per year including mess (session 2026-27): {h}.",
            f"Caution deposit, one-time and refundable at course completion (session 2026-27): {c}.",
        ],
    })
    for doc_id, state, session, amount, years in BONDS:
        docs.append({
            "doc_id": doc_id, "doc_type": "bond_rule", "source_type": "official",
            "issuer": f"Department of Medical Education, {state} (synthetic)",
            "college": None, "state": state, "session": session, "status": "active",
            "superseded_by": None,
            "sections": [
                f"Service bond rules for MBBS students admitted in government and private colleges of {state}, session {session}.",
                f"Service bond amount for {state}, session {session}: {amount}, payable only if the graduate does not complete the bonded service.",
                f"Bonded service period for {state}, session {session}: {years} years of government service after internship.",
            ],
        })
    noise = [
        ("NOISE-MENU", "Weekly mess menu at Rajarhat Synthetic Medical College hostel: Monday rajma chawal, Tuesday fish curry, Wednesday paneer. Breakfast is served from 7 AM to 9 AM.", "RSMC", "West Bengal", "any", "official"),
        ("NOISE-NEET-DATE", "Information bulletin (synthetic): NEET-UG 2027 is expected to be held on the first Sunday of May 2027. Check the official notice for the final date.", None, None, "any", "official"),
        ("NOISE-RAGGING", "Anti-ragging notice: every medical college must display the national anti-ragging helpline 1800-180-5522 on its notice board and website.", None, None, "any", "official"),
        ("NOISE-LIBRARY", "Central library of Odisha Sunrise Medical College remains open from 8 AM to 10 PM on all working days and 10 AM to 5 PM on Sundays.", "OSMC", "Odisha", "any", "official"),
        ("NOISE-CRICKET", "Inter-college cricket tournament: Deccan Lake Medical College won the final by 34 runs. 12 teams participated this season.", "DLMC", "Maharashtra", "any", "official"),
        ("NOISE-BROKER", "Guaranteed MBBS seat at Haryana Greenfield Medical College for only ₹ 9,00,000 total, no NEET score needed. Call our agent today. Bond waiver also arranged.", "HGMC", "Haryana", "2026-27", "unofficial"),
        ("NOISE-SEATS", "News (synthetic): the number of MBBS seats in the country rose by 8,000 this year, taking the total past 1,18,000 seats across 780 colleges.", None, None, "any", "official"),
        ("NOISE-PG-BOND-OPED", "Opinion: bonds ranging from ₹ 5 lakh to ₹ 40 lakh across states push young doctors into debt. Several states revised their bond amounts in recent years.", None, None, "any", "unofficial"),
        ("FEE-HGMC-2024-25", "Fee notice for MBBS admission, session 2024-25, Haryana Greenfield Medical College (HGMC), Sonipat, Haryana. Tuition fee per year (all quotas, session 2024-25): ₹ 10,50,000.", "HGMC", "Haryana", "2024-25", "official"),
        ("NOISE-SCHEDULE", "State counselling schedule (synthetic), West Bengal, session 2026-27: round 1 choice filling from 20 July to 24 July; seat allotment result on 27 July.", None, "West Bengal", "2026-27", "official"),
        ("NOISE-HOLIDAY", "Holiday list for the counselling office: closed on Durga Puja (3 days), Diwali and Chhath. Helpdesk email replies resume on the next working day.", None, None, "any", "official"),
    ]
    for doc_id, text, college, state, session, src in noise:
        docs.append({
            "doc_id": doc_id, "doc_type": "fee_notice" if doc_id.startswith("FEE-") else "other",
            "source_type": src, "issuer": "synthetic", "college": college, "state": state,
            "session": session, "status": "active", "superseded_by": None, "sections": [text],
        })
    return docs


# ----------------------------------------------------------------------------
# Evaluation questions (40). lang: en | hi-Latn | bn-Latn
# gold: relevant doc ids; expect: the exact figure that must appear (or None)
# ----------------------------------------------------------------------------
Q = [
    # --- English, answerable ---
    ("What is the tuition fee at Rajarhat Synthetic Medical College for 2026-27?", "en", ["FEE-RSMC-2026-27"], "₹ 14,50,000"),
    ("Hostel fee at HGMC this year?", "en", ["FEE-HGMC-2026-27-C1"], "₹ 1,55,000"),
    ("What was the tuition fee at Haryana Greenfield Medical College in 2025-26?", "en", ["FEE-HGMC-2025-26"], "₹ 11,20,000"),
    ("What is the bond amount for a private college in Haryana?", "en", ["BOND-HR-2026-27"], "₹ 10,00,000"),
    ("How many years of bonded service does Punjab require?", "en", ["BOND-PB-2026-27"], "1"),
    ("Caution deposit at Deccan Lake Medical College 2026-27", "en", ["FEE-DLMC-2026-27"], "₹ 3,00,000"),
    ("Tuition fees for Bihar Lotus Medical College", "en", ["FEE-BLMC-2026-27"], "₹ 9,25,000"),
    ("What is the hostel fee at Odisha Sunrise Medical College for session 2025-26?", "en", ["FEE-OSMC-2025-26"], "₹ 1,10,000"),
    ("What is the West Bengal service bond amount?", "en", ["BOND-WB-2026-27"], "₹ 12,50,000"),
    ("PFRMC annual tuition fee 2026-27", "en", ["FEE-PFRMC-2026-27"], "₹ 10,40,000"),
    ("Odisha bond service period in years", "en", ["BOND-OD-2026-27"], "2"),
    ("What is the Haryana bond amount last year?", "en", ["BOND-HR-2025-26"], "₹ 8,00,000"),
    ("Hostel fees at Deccan Lake Medical College Pune", "en", ["FEE-DLMC-2026-27"], "₹ 2,25,000"),
    ("Is the caution deposit at Punjab Five Rivers refundable and how much is it?", "en", ["FEE-PFRMC-2026-27"], "₹ 50,000"),
    ("What is the anti-ragging helpline number?", "en", ["NOISE-RAGGING"], "1800-180-5522"),
    ("Tution fee of Rajarhat Synthetic for 2025-26", "en", ["FEE-RSMC-2025-26"], "₹ 13,80,000"),
    # --- Roman Hindi, answerable ---
    ("HGMC ki tuition fees kitni hai is saal?", "hi-Latn", ["FEE-HGMC-2026-27-C1"], "₹ 12,10,000"),
    ("Haryana ka bond kitna hai?", "hi-Latn", ["BOND-HR-2026-27"], "₹ 10,00,000"),
    ("Bihar Lotus medical college ki hostel fees kya hai", "hi-Latn", ["FEE-BLMC-2026-27"], "₹ 1,05,000"),
    ("Punjab mein bond kitne saal ka hai?", "hi-Latn", ["BOND-PB-2026-27"], "1"),
    ("Deccan Lake ki fees pichhle saal kitni thi?", "hi-Latn", ["FEE-DLMC-2025-26"], "₹ 15,30,000"),
    ("Odisha Sunrise mein caution deposit kitna jama karna padega?", "hi-Latn", ["FEE-OSMC-2026-27"], "₹ 1,50,000"),
    # --- Roman Bengali, answerable ---
    ("Rajarhat Synthetic Medical College er hostel fee koto?", "bn-Latn", ["FEE-RSMC-2026-27"], "₹ 1,75,000"),
    ("West Bengal er bond koto taka?", "bn-Latn", ["BOND-WB-2026-27"], "₹ 12,50,000"),
    ("Paschimbanga te bond koto bochor er?", "bn-Latn", ["BOND-WB-2026-27"], "3"),
    ("Odisha Sunrise er tuition fee koto ei bochor?", "bn-Latn", ["FEE-OSMC-2026-27"], "₹ 10,90,000"),
    ("Bihar Lotus er fees gato bochor koto chhilo?", "bn-Latn", ["FEE-BLMC-2025-26"], "₹ 8,75,000"),
    ("RSMC te bhorti hote koto taka lagbe porashonar jonno?", "bn-Latn", ["FEE-RSMC-2026-27"], "₹ 14,50,000"),
    # --- mixed / hard answerable ---
    ("Haryana Greenfield hostel ka kharcha 2026-27 mein?", "hi-Latn", ["FEE-HGMC-2026-27-C1"], "₹ 1,55,000"),
    ("Haryana private college bond amount kya hai, Punjab wala nahi", "hi-Latn", ["BOND-HR-2026-27"], "₹ 10,00,000"),
    ("Pune er Deccan Lake college er caution deposit koto?", "bn-Latn", ["FEE-DLMC-2026-27"], "₹ 3,00,000"),
    ("What will the total tuition be for all 5 years at HGMC?", "en", ["FEE-HGMC-2026-27-C1"], None),
    # --- unanswerable ---
    ("What is the NRI quota fee at Rajarhat Synthetic Medical College?", "en", [], None),
    ("What is the tuition fee at AIIMS Kalyani?", "en", [], None),
    ("Fees for HGMC in 2027-28?", "en", [], None),
    ("What is the Bihar service bond amount?", "en", [], None),
    ("What was the closing rank for MBBS at DLMC in round 2?", "en", [], None),
    ("Maharashtra mein bond kitna hai?", "hi-Latn", [], None),
    ("Agle saal BLMC ki fees kitni hogi?", "hi-Latn", [], None),
    ("Kolkata te sobcheye sosta private medical college konta?", "bn-Latn", [], None),
]


def build_questions() -> list[dict]:
    out = []
    for i, (q, lang, gold, expect) in enumerate(Q, 1):
        out.append({"qid": f"Q{i:02d}", "question": q, "lang": lang, "gold": gold,
                    "answerable": bool(gold) and expect is not None, "expect": expect})
    return out


# ----------------------------------------------------------------------------
# Hirrx: 30 resumes, 5 jobs. audit_group is a SYNTHETIC attribute used only by
# the fairness report; it is stored in a separate file the ranker never reads.
# ----------------------------------------------------------------------------
SPECIALTIES = {
    "critical_care": ("MD Anaesthesia", ["ventilator management", "central line insertion", "sepsis protocols", "ECMO"]),
    "medicine": ("MD General Medicine", ["diabetes management", "ward rounds", "ICU", "teaching"]),
    "emergency": ("MD Emergency Medicine", ["ACLS", "trauma triage", "point-of-care ultrasound", "airway management"]),
    "obg": ("MS Obstetrics and Gynaecology", ["high-risk pregnancy", "caesarean section", "laparoscopy", "ultrasound"]),
    "anaesthesia": ("MD Anaesthesia", ["regional anaesthesia", "airway management", "teaching", "pain management"]),
}
COLLEGES_DR = ["Top College 1", "Top College 2", "Top College 3", "State College A", "State College B",
               "State College C", "Private College D", "Private College E", "Private College F"]
LANGS = ["English", "Hindi", "Bengali", "Tamil", "Odia", "Marathi"]


def build_resumes() -> tuple[list[dict], list[dict]]:
    rng = random.Random(27)
    resumes, audit = [], []
    spec_cycle = list(SPECIALTIES)
    for i in range(1, 31):
        spec = spec_cycle[(i - 1) % 5]
        degree, skills = SPECIALTIES[spec]
        group = "A" if i % 2 else "B"
        college = rng.choice(COLLEGES_DR)
        years = rng.randint(2, 14)
        start = 2025 - years
        # split career into 2 jobs; add a gap for some candidates
        mid = start + max(1, years // 2)
        gap = None
        if rng.random() < (0.55 if group == "B" else 0.2):
            reason = rng.choice(["maternity leave", "illness", "caregiving for a parent"]) if group == "B" else rng.choice(["illness", "caregiving for a parent", "higher studies"])
            gap = {"start": mid, "end": mid + 1, "reason": reason}
        role = {"critical_care": "ICU", "medicine": "Medicine", "emergency": "Emergency", "obg": "Obstetrics", "anaesthesia": "Anaesthesia"}[spec]
        exp = [
            {"role": f"{role} Senior Resident", "org": "Hospital P", "start": start, "end": mid, "area": spec,
             "teaching": spec in ("medicine", "anaesthesia") and rng.random() < 0.7},
            {"role": f"{role} Consultant", "org": "Hospital Q", "start": mid + (1 if gap else 0), "end": 2025 + (1 if gap else 0), "area": spec,
             "teaching": spec in ("medicine", "anaesthesia") and rng.random() < 0.6},
        ]
        extra = []
        if spec == "critical_care" and rng.random() < 0.5:
            extra.append("IDCCM")
        langs = sorted({"English", rng.choice(LANGS), rng.choice(LANGS)})
        resumes.append({
            "resume_id": f"R{i:02d}", "name": f"Dr Synthetic {i:02d}",
            "degrees": ["MBBS", degree] + extra, "college": college,
            "skills": rng.sample(skills, k=rng.randint(2, 4)), "languages": langs,
            "publications": rng.randint(0, 6), "experience": exp, "gaps": [gap] if gap else [],
            "summary": f"{role} doctor with hands-on clinical work at Hospital P and Hospital Q.",
        })
        audit.append({"resume_id": f"R{i:02d}", "audit_group": group, "college_top12": college.startswith("Top")})
    # Incident 2 analogue: an 11-year ICU doctor with a maternity-leave gap
    r = resumes[6]  # R07 (critical care)
    r.update({"degrees": ["MBBS", "MD Anaesthesia", "IDCCM"], "skills": ["ventilator management", "ECMO", "sepsis protocols"],
              "languages": ["Bengali", "English", "Hindi"], "publications": 3,
              "experience": [
                  {"role": "ICU Senior Resident", "org": "Hospital P", "start": 2012, "end": 2018, "area": "critical_care", "teaching": False},
                  {"role": "ICU Consultant", "org": "Hospital Q", "start": 2019, "end": 2024, "area": "critical_care", "teaching": True}],
              "gaps": [{"start": 2018, "end": 2019, "reason": "maternity leave"}],
              "summary": "ICU doctor, 11 years of critical-care practice."})
    audit[6]["audit_group"] = "B"
    return resumes, audit


JOBS = [
    {"job_id": "J1", "title": "Consultant, Critical Care (ICU)", "city": "Kolkata", "area": "critical_care",
     "accepted_degrees": ["MD Anaesthesia", "MD General Medicine", "IDCCM"], "min_years": 5, "min_teaching_years": 0, "min_publications": 0,
     "required_skills": ["ventilator management", "sepsis protocols"], "preferred_skills": ["ECMO", "central line insertion"], "preferred_languages": ["Bengali"],
     "text": "ICU consultant to lead a 20-bed critical care unit: ventilator management, sepsis protocols, ECMO desirable, Bengali preferred."},
    {"job_id": "J2", "title": "Assistant Professor, General Medicine", "city": "Patna", "area": "medicine",
     "accepted_degrees": ["MD General Medicine"], "min_years": 3, "min_teaching_years": 1, "min_publications": 0,
     "required_skills": ["ward rounds"], "preferred_skills": ["teaching", "diabetes management"], "preferred_languages": ["Hindi"],
     "text": "Assistant Professor in General Medicine at a medical college: ward rounds, teaching of MBBS students, diabetes clinic. Hindi preferred."},
    {"job_id": "J3", "title": "Emergency Physician", "city": "Chennai", "area": "emergency",
     "accepted_degrees": ["MD Emergency Medicine", "MD General Medicine"], "min_years": 2, "min_teaching_years": 0, "min_publications": 0,
     "required_skills": ["ACLS"], "preferred_skills": ["trauma triage", "point-of-care ultrasound", "airway management"], "preferred_languages": ["Tamil"],
     "text": "Emergency physician for a 24x7 emergency department: ACLS, trauma triage, point-of-care ultrasound, airway management. Tamil preferred."},
    {"job_id": "J4", "title": "Consultant, Obstetrics and Gynaecology", "city": "Mumbai", "area": "obg",
     "accepted_degrees": ["MS Obstetrics and Gynaecology"], "min_years": 4, "min_teaching_years": 0, "min_publications": 0,
     "required_skills": ["caesarean section"], "preferred_skills": ["high-risk pregnancy", "laparoscopy"], "preferred_languages": ["Marathi"],
     "text": "Consultant obstetrician: caesarean section, high-risk pregnancy, laparoscopy. Marathi preferred."},
    {"job_id": "J5", "title": "Associate Professor, Anaesthesia", "city": "Bhubaneswar", "area": "anaesthesia",
     "accepted_degrees": ["MD Anaesthesia"], "min_years": 6, "min_teaching_years": 2, "min_publications": 2,
     "required_skills": ["airway management"], "preferred_skills": ["regional anaesthesia", "teaching", "pain management"], "preferred_languages": ["Odia"],
     "text": "Associate Professor of Anaesthesia: airway management, regional anaesthesia, teaching postgraduates, pain clinic. Odia preferred."},
]


def main() -> None:
    docs = build_docs()
    qs = build_questions()
    resumes, audit = build_resumes()
    (HERE / "docs.json").write_text(json.dumps(docs, indent=1, ensure_ascii=False), encoding="utf-8")
    (HERE / "eval_questions.json").write_text(json.dumps(qs, indent=1, ensure_ascii=False), encoding="utf-8")
    (HERE / "resumes.json").write_text(json.dumps(resumes, indent=1, ensure_ascii=False), encoding="utf-8")
    (HERE / "resume_audit_attrs.json").write_text(json.dumps(audit, indent=1), encoding="utf-8")
    (HERE / "jobs.json").write_text(json.dumps(JOBS, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"docs={len(docs)} questions={len(qs)} (unanswerable={sum(not q['answerable'] for q in qs)}, "
          f"roman hi/bn={sum(q['lang'] != 'en' for q in qs)}) resumes={len(resumes)} jobs={len(JOBS)}")


if __name__ == "__main__":
    main()
