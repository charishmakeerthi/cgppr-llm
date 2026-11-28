"""E3: Hirrx Match - rules for eligibility, a learned-style similarity for fit,
template explanations, and a fairness report.

Design rules that make Incident 2 impossible by construction:
  * experience = sum of the durations of jobs held; gaps are never an input;
  * gap/leave text is not part of the text that is embedded or compared;
  * college name is not an input (it is kept only in the audit file);
  * explanations may only mention JD requirements, never gaps, leave or college.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .retrieval import CharLSAEncoder

# Faculty thresholds in jobs.json are SYNTHETIC, NMC-style rules; verify against the
# current NMC teacher-eligibility regulations before any real use.

RELATED_AREAS: dict[str, set[str]] = {
    "critical_care": {"critical_care"},
    "medicine": {"medicine", "critical_care"},
    "emergency": {"emergency"},
    "obg": {"obg"},
    "anaesthesia": {"anaesthesia"},
}


@dataclass
class Scored:
    job_id: str
    resume_id: str
    eligible: bool
    score: float
    parts: dict[str, float]
    line1: str
    line2: str


def candidate_areas(r: dict) -> set[str]:
    """Medical specialty areas backed by actual experience (or explicit specialty)."""
    areas = {e["area"] for e in r.get("experience", []) if e.get("end", 0) > e.get("start", 0) and e.get("area")}
    if r.get("specialty"):
        areas.add(r["specialty"])
    return areas


def relevant_years(r: dict, area: str) -> float:
    return float(sum(max(0, e["end"] - e["start"]) for e in r["experience"] if e["area"] == area or (area == "medicine" and e["area"] == "critical_care")))


def teaching_years(r: dict) -> float:
    return float(sum(max(0, e["end"] - e["start"]) for e in r["experience"] if e.get("teaching")))


def profile_text(r: dict) -> str:
    """Text the similarity model sees. Deliberately excludes gaps, leave reasons,
    names and college."""
    parts = [*r["degrees"], *r["skills"], *(e["role"] for e in r["experience"]), r["summary"]]
    text = " ".join(parts)
    return re.sub(
        r"(?i)maternity|paternity|leave|gap|illness|caregiving(?:\s+for\s+(?:a\s+)?(?:parent|child|family|relative))?|career\s+break|sabbatical",
        " ",
        text,
    )


class Matcher:
    def __init__(self, resumes: list[dict], jobs: list[dict]) -> None:
        self.resumes, self.jobs = resumes, jobs
        corpus = [profile_text(r) for r in resumes] + [j["text"] for j in jobs]
        self.enc = CharLSAEncoder(dim=48).fit(corpus)

    def eligibility(self, r: dict, j: dict) -> tuple[bool, list[str]]:
        """Hard rules (not learned) for what regulation or the employer makes mandatory
        (degree, specialty, years, teaching, publications): auditable, change only with sign-off.
        Skills are NOT gates: they are extracted from free text and are scored instead."""
        why: list[str] = []
        if not set(r["degrees"]) & set(j["accepted_degrees"]):
            why.append(f"needs one of {', '.join(j['accepted_degrees'])}")
        allowed_areas = RELATED_AREAS.get(j["area"], {j["area"]})
        areas = candidate_areas(r)
        spec = r.get("specialty")
        if (spec and spec not in allowed_areas) or not (areas & allowed_areas):
            why.append(f"specialty mismatch (requires {j['area']})")
        yrs = relevant_years(r, j["area"])
        if yrs < j["min_years"]:
            why.append(f"{yrs:.0f} of {j['min_years']} required years in this area")
        if teaching_years(r) < j["min_teaching_years"]:
            why.append(f"{teaching_years(r):.0f} of {j['min_teaching_years']} required teaching years")
        if r["publications"] < j["min_publications"]:
            why.append(f"{r['publications']} of {j['min_publications']} required publications")
        return (not why), why

    def score(self, r: dict, j: dict) -> Scored:
        ok, why = self.eligibility(r, j)
        sim = float(self.enc.encode([profile_text(r)])[0] @ self.enc.encode([j["text"]])[0])
        yrs = relevant_years(r, j["area"])
        exp = min(1.0, yrs / (2 * max(1, j["min_years"])))
        req = [s for s in j["required_skills"] if s in r["skills"]]
        pref = [s for s in j["preferred_skills"] if s in r["skills"]]
        lang = 1.0 if set(j["preferred_languages"]) & set(r["languages"]) else 0.0
        parts = {"similarity": 30 * max(0.0, sim), "experience": 25 * exp,
                 "core_skills": 25 * len(req) / max(1, len(j["required_skills"])),
                 "preferred_skills": 10 * len(pref) / max(1, len(j["preferred_skills"])), "language": 10 * lang}
        total = round(sum(parts.values()), 2)
        if ok:
            line1 = (f"Eligible: {', '.join(d for d in r['degrees'] if d in j['accepted_degrees'])}; "
                     f"{yrs:.0f} yrs relevant experience vs {j['min_years']} required; score {total:.1f}/100.")
            miss = [s for s in j["required_skills"] + j["preferred_skills"] if s not in r["skills"]]
            got = ", ".join(req + pref) or "none of the listed skills"
            line2 = f"Has: {got}." + (f" Not shown: {', '.join(miss)}." if miss else "") + ("" if lang else f" Preferred language ({'/'.join(j['preferred_languages'])}) not listed.")
        else:
            line1 = "Not eligible under the job's mandatory rules: " + "; ".join(why) + "."
            line2 = "Shown below eligible candidates; recruiter can override with a recorded reason."
        return Scored(j["job_id"], r["resume_id"], ok, total, parts, line1, line2)

    def rank(self, j: dict) -> list[Scored]:
        s = [self.score(r, j) for r in self.resumes]
        return sorted(s, key=lambda x: (not x.eligible, -x.score, x.resume_id))


def naive_score(r: dict, j: dict) -> float:
    """What the pilot did, approximately: continuity counted as quality.
    Used ONLY to show the contrast in the fairness report."""
    yrs = relevant_years(r, j["area"])
    gap_years = sum(g["end"] - g["start"] for g in r["gaps"])
    top = 15.0 if r.get("_college_top") else 0.0
    return 30 * min(1.0, yrs / (2 * max(1, j["min_years"]))) - 12 * gap_years + top + 20 * len(set(j["preferred_skills"]) & set(r["skills"])) / max(1, len(j["preferred_skills"]))


def fairness_report(rank_fn: Callable[[dict], list[str]], resumes: list[dict], jobs: list[dict], audit: dict[str, dict], k: int = 10) -> dict:
    """Top-k selection rate per synthetic group, pooled over jobs; the ranker
    never sees `audit`. Selection-rate ratio < 0.8 (four-fifths) is flagged."""
    sel = {"A": [0, 0], "B": [0, 0]}
    top_sel = {True: [0, 0], False: [0, 0]}
    for j in jobs:
        ranked = rank_fn(j)
        topk = set(ranked[:k])
        for r in resumes:
            g = audit[r["resume_id"]]["audit_group"]
            t = audit[r["resume_id"]]["college_top12"]
            sel[g][1] += 1
            sel[g][0] += r["resume_id"] in topk
            top_sel[t][1] += 1
            top_sel[t][0] += r["resume_id"] in topk
    rate = {g: a / b for g, (a, b) in sel.items()}
    trate = {t: a / b for t, (a, b) in top_sel.items()}
    ratio = min(rate.values()) / max(rate.values()) if max(rate.values()) else float("nan")
    tratio = min(trate.values()) / max(trate.values()) if max(trate.values()) else float("nan")
    return {"rate_A": rate["A"], "rate_B": rate["B"], "ratio": ratio, "flag": ratio < 0.8,
            "rate_top_college": trate[True], "rate_other_college": trate[False], "college_ratio": tratio}


def load(data: Path) -> tuple[list[dict], list[dict], dict[str, dict]]:
    resumes = json.loads((data / "resumes.json").read_text(encoding="utf-8"))
    jobs = json.loads((data / "jobs.json").read_text(encoding="utf-8"))
    audit = {a["resume_id"]: a for a in json.loads((data / "resume_audit_attrs.json").read_text(encoding="utf-8"))}
    return resumes, jobs, audit


def without_gaps(r: dict) -> dict:
    return {**r, "gaps": []}


def gap_invariance(m: Matcher, resume_id: str) -> list[tuple[str, float, float]]:
    """Score with the recorded gap vs. the same resume with the gap deleted."""
    r = next(x for x in m.resumes if x["resume_id"] == resume_id)
    return [(j["job_id"], m.score(r, j).score, m.score(without_gaps(r), j).score) for j in m.jobs]

