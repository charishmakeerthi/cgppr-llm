"""E2: evaluation of Counsellor Assist on the 40-question synthetic set."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .guard import numeric_guard
from .numbers import number_values
from .qa import Answer, CounsellorAssist, NaiveGenerator


@dataclass
class Row:
    qid: str
    lang: str
    answerable: bool
    gold: list[str]
    expect: str | None
    ans: Answer
    rank_docs: list[str]


def _metrics(rows: list[Row]) -> dict[str, float]:
    ansable = [r for r in rows if r.answerable and r.gold]
    rec5 = [any(d in r.gold for d in r.rank_docs[:5]) for r in ansable]
    rr = []
    for r in ansable:
        ranks = [i for i, d in enumerate(r.rank_docs[:10], 1) if d in r.gold]
        rr.append(1 / ranks[0] if ranks else 0.0)
    answered = [r for r in rows if not r.ans.refused]
    cites = [(c, r) for r in answered for c in r.ans.citations]
    cit_prec = sum(c in r.gold for c, r in cites) / len(cites) if cites else float("nan")
    faithful = []
    for r in answered:
        g = numeric_guard(r.ans.text, r.ans.used_chunks)
        faithful.append(g.ok)
    correct_decision = [(not r.ans.refused) == r.answerable for r in rows]
    unans = [r for r in rows if not r.answerable]
    # exact figure correctness on answered answerable questions
    right = [r for r in answered if r.answerable and r.expect and number_values(r.expect) <= number_values(r.ans.text)]
    wrong_fig = [r for r in answered if (not r.answerable) or (r.expect and not number_values(r.expect) <= number_values(r.ans.text))]
    n = lambda xs: sum(xs) / len(xs) if xs else float("nan")  # noqa: E731
    return {
        "n": len(rows),
        "recall@5": n(rec5),
        "MRR": n(rr),
        "citation precision": cit_prec,
        "numeric faithfulness": n(faithful),
        "refusal accuracy": n(correct_decision),
        "refusal on unanswerable": n([r.ans.refused for r in unans]),
        "answered correctly": len(right) / max(1, sum(r.answerable for r in rows)),
        "wrong figures served": float(len(wrong_fig)),
    }


def run_eval(assist: CounsellorAssist, qpath: Path, generator: str = "grounded", use_guard: bool = True) -> tuple[dict[str, dict[str, float]], list[Row]]:
    qs = json.loads(qpath.read_text(encoding="utf-8"))
    naive = NaiveGenerator(assist)
    rows: list[Row] = []
    for q in qs:
        a = assist.answer(q["question"], use_guard=use_guard) if generator == "grounded" else naive.answer(q["question"], use_guard=use_guard)
        rows.append(Row(q["qid"], q["lang"], q["answerable"], q["gold"], q["expect"], a, a.retrieved_docs))
    out = {
        "all": _metrics(rows),
        "English": _metrics([r for r in rows if r.lang == "en"]),
        "Roman hi/bn": _metrics([r for r in rows if r.lang != "en"]),
    }
    return out, rows


def format_table(results: dict[str, dict[str, float]], title: str) -> str:
    cols = list(results)
    keys = list(next(iter(results.values())))
    w = max(len(k) for k in keys) + 2
    lines = [title, f"{'metric':<{w}}" + "".join(f"{c:>14}" for c in cols)]
    lines.append("-" * len(lines[-1]))
    for k in keys:
        cells = []
        for c in cols:
            v = results[c][k]
            cells.append(f"{v:>14.0f}" if k in ("n", "wrong figures served") else f"{v:>14.2f}")
        lines.append(f"{k:<{w}}" + "".join(cells))
    return "\n".join(lines)
