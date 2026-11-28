"""Extract and normalise numbers written the Indian way.

"₹ 10,00,000", "Rs 10 lakh", "10 lac", "das lakh", "1.5 crore", "1800-180-5522",
"2026-27", "dosh hajar", "seven lakh fifty thousand", "twenty five lakh" all become
comparable canonical values, so the numeric guard can tell whether a figure in
an answer is really present in a cited source.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_WORD_VALS: dict[str, int] = {
    # English
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    # Roman Hindi
    "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "panch": 5,
    "chhe": 6, "che": 6, "saat": 7, "sat": 7, "aath": 8, "ath": 8, "nau": 9, "das": 10,
    "gyarah": 11, "barah": 12, "terah": 13, "chaudah": 14, "pandrah": 15,
    "solah": 16, "satrah": 17, "atharah": 18, "unnees": 19,
    "bees": 20, "pachees": 25, "pachis": 25, "tees": 30, "chalis": 40,
    "pachas": 50, "saath": 60, "sattar": 70, "assi": 80, "nabbe": 90,
    # Roman Bengali
    "dui": 2, "tin": 3, "chhoy": 6, "choy": 6, "at": 8, "noy": 9, "dosh": 10,
    "egaro": 11, "baro": 12, "tero": 13, "chouddo": 14, "ponero": 15,
    "sholo": 16, "shotero": 17, "atharo": 18, "unish": 19,
    "kuri": 20, "ponchish": 25, "trish": 30, "chollish": 40,
    "ponchash": 50, "shat": 60, "shottor": 70, "ashi": 80, "nobboi": 90,
}
_WORD_SCALES: dict[str, int] = {
    "hundred": 100, "sau": 100, "sho": 100, "shoto": 100,
    "thousand": 1_000, "thousands": 1_000, "hazar": 1_000, "hajar": 1_000,
    "lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000, "lokkho": 100_000,
    "crore": 10_000_000, "crores": 10_000_000, "koti": 10_000_000,
}
_SCALE: dict[str, float] = {
    "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "l": 1e5, "lokkho": 1e5,
    "crore": 1e7, "crores": 1e7, "cr": 1e7, "koti": 1e7,
    "thousand": 1e3, "thousands": 1e3, "hazar": 1e3, "hajar": 1e3, "k": 1e3,
    "hundred": 1e2, "sau": 1e2, "sho": 1e2, "shoto": 1e2,
}
# Words that are also common English prepositions/verbs ("at HGMC", "do you"):
# treat them as number words only when immediately followed by a scale word.
_AMBIGUOUS_VALS = {"at", "do"}

_PHONE = re.compile(r"\b\d{3,4}-\d{3}-\d{4}\b")
_SESSION = re.compile(r"\b(20\d\d)\s*-\s*(\d\d)\b")
_NUM = re.compile(
    r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|lokkho|crores?|cr|koti|thousands?|hazar|hajar|hundred|sau|shoto|sho|k|l)?\b",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"[a-zA-Z]+(?:-[a-zA-Z]+)*|\S+")


@dataclass(frozen=True)
class Num:
    text: str
    value: str  # canonical key: "n:1000000", "session:2026-27", "phone:18001805522"


def _canon(x: float) -> str:
    return f"n:{round(x, 4):g}" if x != int(x) else f"n:{int(x)}"


def _extract_word_numbers(text: str) -> tuple[list[Num], str]:
    """Parse multi-word Indian/English number phrases that include at least one scale."""
    matches = list(_TOKEN_RE.finditer(text))
    words = [m.group(0).lower() for m in matches]
    found: list[Num] = []
    spans: list[tuple[int, int]] = []
    n = len(words)
    i = 0

    def _expand(w: str) -> list[str]:
        parts = w.split("-")
        if len(parts) > 1 and all(p in _WORD_VALS or p in _WORD_SCALES for p in parts):
            return parts
        return [w]

    while i < n:
        w = words[i]
        parts0 = _expand(w)
        if not any(p in _WORD_VALS for p in parts0):
            i += 1
            continue
        if w in _AMBIGUOUS_VALS and (i + 1 >= n or words[i + 1] not in _WORD_SCALES):
            i += 1
            continue
        j = i
        phrase_parts: list[str] = []
        has_scale = False
        while j < n:
            wj = words[j]
            if wj == "and" and j > i and j + 1 < n:
                nxt = _expand(words[j + 1])
                if any(p in _WORD_VALS or p in _WORD_SCALES for p in nxt):
                    j += 1
                    continue
                break
            pj = _expand(wj)
            if not all(p in _WORD_VALS or p in _WORD_SCALES for p in pj):
                break
            if wj in _AMBIGUOUS_VALS and (j + 1 >= n or words[j + 1] not in _WORD_SCALES):
                break
            for p in pj:
                if p in _WORD_SCALES:
                    has_scale = True
                phrase_parts.append(p)
            j += 1
        if has_scale and phrase_parts:
            total = 0
            current = 0
            for p in phrase_parts:
                if p in _WORD_VALS:
                    current += _WORD_VALS[p]
                elif p in _WORD_SCALES:
                    sc = _WORD_SCALES[p]
                    if sc == 100:
                        current = (current or 1) * 100
                    else:
                        total += (current or 1) * sc
                        current = 0
            val = total + current
            start, end = matches[i].start(), matches[j - 1].end()
            found.append(Num(text[start:end], _canon(float(val))))
            spans.append((start, end))
            i = j
        else:
            i += 1
    if not spans:
        return found, text
    out_parts: list[str] = []
    pos = 0
    for start, end in spans:
        out_parts.append(text[pos:start])
        out_parts.append(" ")
        pos = end
    out_parts.append(text[pos:])
    return found, "".join(out_parts)


def extract_numbers(text: str) -> list[Num]:
    """Return every numeric mention with a canonical value."""
    found: list[Num] = []
    s = text
    for m in _PHONE.finditer(s):
        found.append(Num(m.group(0), "phone:" + m.group(0).replace("-", "")))
    s = _PHONE.sub(" ", s)
    for m in _SESSION.finditer(s):
        found.append(Num(m.group(0), f"session:{m.group(1)}-{m.group(2)}"))
    s = _SESSION.sub(" ", s)
    word_nums, s = _extract_word_numbers(s)
    found.extend(word_nums)
    for m in _NUM.finditer(s):
        raw, unit = m.group(1), (m.group(2) or "").lower()
        digits = raw.replace(",", "")
        if not digits or digits == ".":
            continue
        try:
            val = float(digits)
        except ValueError:
            continue
        if unit:
            val *= _SCALE[unit]
        found.append(Num(m.group(0).strip(), _canon(val)))
    return found


def number_values(text: str) -> set[str]:
    return {n.value for n in extract_numbers(text)}
