"""Counsellor Assist: grounded, cited, refusing, numerically guarded Q&A.

Generation is a deterministic template-extractive stub (no LLM is needed to run
the prototype). It plays the role of the production answerer: it may only state
a figure copied from a retrieved, metadata-matched chunk, and it must cite it.
`NaiveGenerator` imitates the consultant's unguarded pipeline (no entity filter,
stale documents allowed, rounding) so the guard has something real to catch.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .guard import GuardResult, numeric_guard
from .retrieval import Chunk, Hit, HybridRetriever, load_chunks
from .text import COLLEGE_ALIASES, MENU_HINTS, Query, parse_query, tokens

COLLEGE_NAMES = {
    "RSMC": "Rajarhat Synthetic Medical College", "HGMC": "Haryana Greenfield Medical College",
    "PFRMC": "Punjab Five Rivers Medical College", "BLMC": "Bihar Lotus Medical College",
    "OSMC": "Odisha Sunrise Medical College", "DLMC": "Deccan Lake Medical College",
}
FIELD_PATTERN = {
    "tuition": r"tuition fee per year", "hostel": r"hostel fee per year", "caution": r"caution deposit",
    "bond_amount": r"service bond amount", "bond_years": r"bonded service period",
}
LABELS = {
    "en": {"tuition": "the tuition fee per year", "hostel": "the hostel fee per year (including mess)",
           "caution": "the one-time refundable caution deposit", "bond_amount": "the service bond amount",
           "bond_years": "the bonded service period"},
    "hi-Latn": {"tuition": "saalana tuition fee", "hostel": "hostel fee (mess sahit) prati saal",
                "caution": "caution deposit (ek baar, refundable)", "bond_amount": "service bond ki raashi",
                "bond_years": "bonded service ki avadhi"},
    "bn-Latn": {"tuition": "bochore tuition fee", "hostel": "hostel fee (mess soho) bochore",
                "caution": "caution deposit (ekbar, ferotyoggo)", "bond_amount": "service bond er poriman",
                "bond_years": "bonded service er meyad"},
}
REFUSAL = {
    "en": "I cannot confirm this from the official documents I hold for session {s}. I have asked a NEET.info counsellor to call you back.",
    "hi-Latn": "Session {s} ke official documents mein main iski pushti nahi kar sakta. NEET.info counsellor aapko call karenge.",
    "bn-Latn": "Session {s} er official document theke ami eta nischit korte parchhi na. NEET.info counsellor apnake phone korben.",
}
YEARS_WORD = {"en": "years", "hi-Latn": "saal", "bn-Latn": "bochor"}
GENERIC_WORDS = {"medical", "college", "mbbs", "fee", "private", "government", "number"}


@dataclass
class Answer:
    question: str
    text: str
    refused: bool
    citations: list[str]
    retrieved_docs: list[str]
    lang: str
    reason: str = ""
    guard: GuardResult | None = None
    used_chunks: dict[str, str] = field(default_factory=dict)


def _amount(text: str, fld: str) -> str | None:
    if fld == "bond_years":
        m = re.search(r"(\d+) years", text)
        return m.group(1) if m else None
    m = re.search(r"₹\s?\d[\d,]*\d", text)
    return m.group(0) if m else None


def _render_field(lang: str, fld: str, c: Chunk, amount: str) -> str:
    lang = lang if lang in LABELS else "en"
    label = LABELS[lang][fld]
    if fld == "bond_years":
        amount = f"{amount} {YEARS_WORD[lang]}"
    where = COLLEGE_NAMES.get(c.college or "", c.state or "") if fld not in ("bond_amount", "bond_years") else c.state
    cite = f"[{c.doc_id}]"
    if lang == "hi-Latn":
        return f"{where} mein session {c.session} ke liye {label} {amount} hai {cite}."
    if lang == "bn-Latn":
        return f"{where} e session {c.session} er {label} {amount} {cite}."
    return f"For {where}, session {c.session}, {label} is {amount} {cite}."


def _render(q: Query, c: Chunk, amount: str) -> str:
    return _render_field(q.lang, q.field or "tuition", c, amount)


class CounsellorAssist:
    def __init__(self, docs_path: Path) -> None:
        self.chunks = load_chunks(docs_path)
        self.retriever = HybridRetriever(self.chunks)
        self.doc_text: dict[str, str] = defaultdict(str)
        for c in self.chunks:
            self.doc_text[c.doc_id] += " " + c.text

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _entity_ok_for(college: str | None, state: str | None, fld: str, c: Chunk) -> bool:
        """Incident-1 fix: a figure may only come from a chunk whose metadata
        matches the entity the family asked about (college, or state for bonds)."""
        if fld in ("bond_amount", "bond_years"):
            return c.doc_type == "bond_rule" and state is not None and c.state == state
        if fld in ("tuition", "hostel", "caution"):
            return c.doc_type == "fee_notice" and college is not None and c.college == college
        return True

    def _entity_ok(self, q: Query, c: Chunk) -> bool:
        return self._entity_ok_for(q.college, q.state, q.field or "", c)

    def _refuse(self, q: Query, hits: list[Hit], reason: str, message: str | None = None) -> Answer:
        lang = q.lang if q.lang in REFUSAL else "en"
        text = message if message is not None else REFUSAL[lang].format(s=q.session)
        return Answer(q.raw, text, True, [], HybridRetriever.doc_ranking(hits), q.lang, reason)

    # ------------------------------------------------------------------ main API
    def retrieve(self, question: str, k: int = 10) -> tuple[Query, list[Hit]]:
        q = parse_query(question)
        return q, self.retriever.search(q, k=k)

    def _resolve_tasks(self, q: Query) -> list[tuple[str | None, str | None, str]]:
        """Expand query into (college, state, field) targets for single or multi-entity queries."""
        tasks: list[tuple[str | None, str | None, str]] = []
        bond_states = q.explicit_states if q.explicit_states else (q.states if q.states else [None])
        fee_colleges = q.colleges if q.colleges else [None]
        for fld in q.fields:
            if fld in ("bond_amount", "bond_years"):
                for st in bond_states:
                    tasks.append((None, st, fld))
            elif fld in ("tuition", "hostel", "caution"):
                for col in fee_colleges:
                    tasks.append((col, None, fld))
        return tasks

    def answer(self, question: str, use_guard: bool = True) -> Answer:
        q = parse_query(question)
        k = max(10, 8 * max(1, len(q.colleges) + len(q.states)))
        hits = self.retriever.search(q, k=k)
        docs = HybridRetriever.doc_ranking(hits)
        if q.unknown_entity:
            return self._refuse(q, hits, "college not in our document set")
        if not hits:
            return self._refuse(q, hits, f"no official documents for session {q.session}")
        if q.field == "unsupported_fee":
            return self._refuse(q, hits, "fee type not in the official fact schema")
        if q.aggregate_total and q.field in ("tuition", "hostel", None):
            return self._refuse(
                q, hits,
                "multi-year total not published in official notices",
                f"Official notices for session {q.session} publish only the annual fee and do not state a multi-year total or whether fees change each year. I have asked a NEET.info counsellor to call you back.",
            )
        used: dict[str, str] = {}
        if q.fields:
            tasks = self._resolve_tasks(q)
            drafts: list[str] = []
            missing_any = False
            for col, st, fld in tasks:
                sub_q = Query(raw=q.raw, lang=q.lang, session=q.session, college=col, state=st, field=fld)
                cands = [
                    h.chunk for h in hits
                    if self._entity_ok_for(col, st, fld, h.chunk) and re.search(FIELD_PATTERN[fld], h.chunk.text, re.I)
                ]
                if not cands:
                    # Fallback targeted search for secondary entities not in top-k global hits
                    sub_hits = self.retriever.search(sub_q, k=10)
                    cands = [
                        h.chunk for h in sub_hits
                        if self._entity_ok_for(col, st, fld, h.chunk) and re.search(FIELD_PATTERN[fld], h.chunk.text, re.I)
                    ]
                if not cands:
                    missing_any = True
                    continue
                c = cands[0]
                amt = _amount(c.text, fld)
                if not amt:
                    missing_any = True
                    continue
                drafts.append(_render_field(q.lang, fld, c, amt))
                used[c.doc_id] = (used[c.doc_id] + " " + c.text).strip() if c.doc_id in used else c.text
            if not drafts:
                return self._refuse(q, hits, "no matching official chunk for this entity/field/session")
            if missing_any:
                drafts.append("I could not confirm all requested items from official documents; a NEET.info counsellor will call you back.")
            draft = " ".join(drafts)
            cite_list = list(used)
        else:
            # generic question: enforce entity scoping if a college or explicit state was given
            ent = {t for alias in COLLEGE_ALIASES for t in alias.split()}
            want = {t for t in tokens(question) if t not in GENERIC_WORDS and t not in ent}
            scoped = [
                h.chunk for h in hits
                if (not q.colleges or h.chunk.college in q.colleges)
                and (not q.explicit_states or h.chunk.state in q.explicit_states or h.chunk.state is None)
                and (not q.is_menu or h.chunk.doc_type != "fee_notice")
            ]
            if not scoped or not want:
                return self._refuse(q, hits, "no matching official chunk for this entity/session")
            top = max(
                scoped[:5],
                key=lambda ch: len(want & set(tokens(ch.text))) / len(want),
            )
            have = set(tokens(top.text))
            if q.is_menu and not (want & MENU_HINTS & have):
                return self._refuse(q, hits, "no menu document covers the question")
            if len(want & have) / len(want) < 0.6:
                return self._refuse(q, hits, "no chunk covers the question")
            c = top
            body = top.text.split("] ", 1)[-1].strip()
            if body.endswith((".", "!", "?")):
                draft = f"{body[:-1]} [{top.doc_id}]{body[-1]}"
            else:
                draft = f"{body} [{top.doc_id}]."
            used = {c.doc_id: c.text}
            cite_list = [c.doc_id]
        if not use_guard:
            return Answer(q.raw, draft, False, cite_list, docs, q.lang, "unguarded", None, used)
        g = numeric_guard(draft, used)
        if g.blocked:
            return self._refuse(q, hits, f"numeric guard blocked: {g.unsupported}")
        return Answer(q.raw, g.text, False, g.cited, docs, q.lang, "ok" if g.ok else "rewritten", g, used)


class NaiveGenerator:
    """Imitates the consultant's pipeline: top-5 chunks with NO metadata
    filters, first figure it can find, rounded to lakh, cites the top document."""

    def __init__(self, assist: CounsellorAssist) -> None:
        self.a = assist

    def answer(self, question: str, use_guard: bool) -> Answer:
        q = parse_query(question)
        hits = self.a.retriever.search(q, k=5, filters=False)
        docs = HybridRetriever.doc_ranking(hits)
        if not hits:
            return Answer(question, "", True, [], docs, q.lang, "no hits")
        cite = hits[0].chunk.doc_id
        fig = None
        for h in hits:
            m = re.search(r"₹\s?([\d,]+)", h.chunk.text)
            if m:
                fig = int(m.group(1).replace(",", ""))
                break
        if fig is None:
            text = f"{hits[0].chunk.text.split('] ', 1)[-1]} [{cite}]"
        else:
            lakh = fig / 1e5
            shown = f"₹ {lakh:g} lakh" if lakh == int(lakh) else f"about ₹ {round(lakh):g} lakh"
            text = f"The amount is {shown} [{cite}]."
        used = {d: self.a.doc_text[d] for d in docs}
        if not use_guard:
            return Answer(question, text, False, [cite], docs, q.lang, "naive-unguarded", None, used)
        g = numeric_guard(text, used)
        if g.blocked:
            return Answer(question, "", True, [], docs, q.lang, f"guard blocked {g.unsupported}", g, used)
        return Answer(question, g.text, False, g.cited, docs, q.lang, "naive-guarded", g, used)
