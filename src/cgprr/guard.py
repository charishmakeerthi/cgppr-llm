"""Numeric guard: no number may reach a family unless it appears in a cited chunk.

Policy (C3): every numeric mention in the answer is normalised (Indian digit
grouping, lakh/crore, number words, sessions, phone numbers) and must match a
number in the specific document cited for that sentence/claim. Sentences carrying
an unsupported or uncited number are removed ("rewrite"); if nothing useful is
left, the answer is blocked.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .numbers import extract_numbers, number_values

CITATION = re.compile(r"\[([A-Z0-9][A-Z0-9\-]+(?:\s*,\s*[A-Z0-9][A-Z0-9\-]+)*)\]")


@dataclass
class GuardResult:
    ok: bool                      # True if the original answer passed untouched
    text: str                     # answer to show (possibly rewritten); "" if blocked
    blocked: bool                 # True if nothing safe remained
    unsupported: list[str] = field(default_factory=list)
    cited: list[str] = field(default_factory=list)


def cited_ids(answer: str) -> list[str]:
    ids: list[str] = []
    for m in CITATION.finditer(answer):
        ids += [x.strip() for x in m.group(1).split(",")]
    return ids


def strip_citations(text: str) -> str:
    return CITATION.sub(" ", text)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?।])\s+", text.strip()) if s]


def _sentence_unsupported(sent: str, doc_nums: dict[str, set[str]]) -> list[str]:
    """Verify numbers in one sentence strictly against the citations inside that sentence."""
    matches = list(CITATION.finditer(sent))
    if not matches:
        return [n.text for n in extract_numbers(strip_citations(sent))]

    # Single citation in the sentence: every number in the sentence must be
    # supported by that specific sentence citation.
    if len(matches) == 1:
        ids = [x.strip() for x in matches[0].group(1).split(",")]
        allowed: set[str] = set()
        for d in ids:
            allowed |= doc_nums.get(d, set())
        nums = extract_numbers(strip_citations(sent))
        return [n.text for n in nums if n.value not in allowed]

    # Multiple citation brackets inside one sentence: scope each preceding clause
    # to its own citation bracket, and reject any uncited trailing numbers.
    missing: list[str] = []
    pos = 0
    for m in matches:
        seg = sent[pos:m.start()]
        ids = [x.strip() for x in m.group(1).split(",")]
        allowed = set()
        for d in ids:
            allowed |= doc_nums.get(d, set())
        missing.extend(n.text for n in extract_numbers(seg) if n.value not in allowed)
        pos = m.end()
    tail = sent[pos:]
    missing.extend(n.text for n in extract_numbers(tail))
    return missing


def numeric_guard(answer: str, chunks_by_doc: dict[str, str]) -> GuardResult:
    """Check `answer` against the text of the documents it cites.

    `chunks_by_doc` maps doc_id -> text of the retrieved chunk(s) for that doc.
    A citation to a doc that was not retrieved counts as no support at all.
    Each numerical sentence must carry its own valid citation, and numbers are
    checked only against the document(s) cited in that sentence/clause.
    """
    cites = cited_ids(answer)
    doc_nums = {d: number_values(txt) for d, txt in chunks_by_doc.items()}
    kept: list[str] = []
    bad: list[str] = []
    for sent in _sentences(answer):
        missing = _sentence_unsupported(sent, doc_nums)
        if missing:
            bad.extend(missing)
        else:
            kept.append(sent)
    if not bad:
        return GuardResult(ok=True, text=answer, blocked=False, cited=cites)
    rewritten = " ".join(kept).strip()
    kept_cites = cited_ids(rewritten)
    # a rewrite is only useful if it still carries a cited claim
    blocked = not rewritten or not kept_cites
    return GuardResult(ok=False, text="" if blocked else rewritten, blocked=blocked, unsupported=bad, cited=kept_cites if not blocked else cites)
