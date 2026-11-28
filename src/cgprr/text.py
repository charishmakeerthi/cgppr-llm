"""Text normalisation, Roman-script Hindi/Bengali handling and query parsing."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

CURRENT_SESSION = "2026-27"
PREVIOUS_SESSION = "2025-26"
NEXT_SESSION = "2027-28"

# Roman-script Hindi / Bengali (and common misspellings) -> canonical English
# token. This is approach (1) of C2: normalise before retrieval.
LEXICON: dict[str, str] = {
    # fee words
    "fees": "fee", "fee": "fee", "phees": "fee", "fis": "fee", "shulk": "fee", "shulka": "fee",
    "tution": "tuition", "tuition": "tuition", "porashona": "tuition", "porashonar": "tuition", "padhai": "tuition",
    "kharcha": "fee", "khoroch": "fee", "taka": "amount", "rupaye": "amount", "rupees": "amount", "paisa": "amount",
    "hostel": "hostel", "hostal": "hostel", "chhatrabas": "hostel", "chatrabas": "hostel",
    "caution": "caution", "jamanat": "caution", "deposit": "deposit", "jama": "deposit",
    "bond": "bond", "baand": "bond", "bondo": "bond", "bonded": "bond",
    # duration
    "saal": "years", "sal": "years", "bochor": "years", "bochhor": "years", "borsho": "years", "years": "years", "year": "years",
    # states / places
    "paschimbanga": "west bengal", "poschimbongo": "west bengal", "bangla": "west bengal", "bengal": "bengal",
    "hariyana": "haryana", "orissa": "odisha", "panjab": "punjab",
    # question words (kept as hints, removed from retrieval tokens)
    "kitna": "how_much", "kitni": "how_much", "kitne": "how_many", "koto": "how_much", "kato": "how_much",
}
STOP = {
    "the", "a", "an", "is", "at", "of", "for", "in", "and", "to", "what", "was", "will", "be", "how", "much", "many",
    "does", "do", "it", "this", "that", "on", "by", "with", "are", "require", "requires", "all",
    # Roman Hindi
    "ki", "ka", "ke", "kya", "hai", "hain", "thi", "tha", "mein", "me", "se", "ko", "wala", "nahi", "padega", "karna", "hogi", "kitna", "kitni", "kitne",
    # Roman Bengali
    "er", "te", "e", "koto", "ki", "chhilo", "ache", "lagbe", "hote", "jonno", "ei", "konta", "kato",
    "how_much", "how_many", "amount",
}
HI_MARKERS = {"kya", "hai", "kitna", "kitni", "kitne", "ka", "ki", "ke", "mein", "saal", "thi", "padega", "hogi", "wala", "nahi", "agle", "pichhle"}
BN_MARKERS = {"koto", "er", "bochor", "chhilo", "lagbe", "te", "ei", "gato", "taka", "jonno", "konta", "sobcheye", "hote", "porashonar"}

STATES = ["West Bengal", "Haryana", "Punjab", "Bihar", "Odisha", "Maharashtra", "Tamil Nadu", "Delhi"]
CITY_STATES = {
    "kolkata": "West Bengal", "calcutta": "West Bengal",
    "sonipat": "Haryana", "jalandhar": "Punjab",
    "gaya": "Bihar", "patna": "Bihar",
    "cuttack": "Odisha", "bhubaneswar": "Odisha",
    "pune": "Maharashtra", "mumbai": "Maharashtra",
    "chennai": "Tamil Nadu",
}
STATE_ALIASES = {s.lower(): s for s in STATES} | {"bengal": "West Bengal", "wb": "West Bengal"} | CITY_STATES

COLLEGE_ALIASES: dict[str, str] = {
    "rsmc": "RSMC", "rajarhat synthetic": "RSMC", "rajarhat": "RSMC",
    "hgmc": "HGMC", "haryana greenfield": "HGMC", "greenfield": "HGMC",
    "pfrmc": "PFRMC", "punjab five rivers": "PFRMC", "five rivers": "PFRMC",
    "blmc": "BLMC", "bihar lotus": "BLMC", "lotus": "BLMC",
    "osmc": "OSMC", "odisha sunrise": "OSMC", "sunrise": "OSMC",
    "dlmc": "DLMC", "deccan lake": "DLMC",
}
COLLEGE_STATE = {"RSMC": "West Bengal", "HGMC": "Haryana", "PFRMC": "Punjab", "BLMC": "Bihar", "OSMC": "Odisha", "DLMC": "Maharashtra"}
# Fee types that exist in the real world but not in our fact schema.
UNSUPPORTED_FEE_QUALIFIERS = {"nri", "transport", "bus", "exam", "examination", "library", "uniform", "registration", "application", "counselling"}
# Queries about hostel mess menus / food / timings rather than hostel fees.
MENU_HINTS = {"menu", "breakfast", "lunch", "dinner", "food", "meal", "meals", "khana", "khabar", "tiffin", "timetable", "timing", "timings"}
FEE_WORDS = {"fee", "fees", "phees", "fis", "shulk", "shulka", "kharcha", "khoroch", "cost", "charge", "charges", "amount", "taka", "rupaye", "rupees", "paisa"}
# Names of colleges we know exist but hold no documents for -> must refuse.
UNKNOWN_COLLEGE_CODES = {"aiims", "jipmer", "cmc", "kmc", "afmc"}
_AGGREGATE_TOTAL_RE = re.compile(
    r"\b(?:all\s+\d+\s+years?|\d+\s*-?\s*years?\s+(?:total|tuition|hostel|fee|fees)|"
    r"(?:total|full|entire|complete|whole)\s+(?:course|mbbs|\d+\s*-?\s*years?)|"
    r"(?:for|over)\s+(?:all\s+)?(?:[2-9]|two|three|four|five|six)\s+years?|"
    r"(?:paanch|panch|char|teen|do|[2-9])\s+(?:saal|bochor)|"
    r"poore\s+course|sob\s+miliye|mot\s+khoroch)\b"
)


def fold(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def tokens(text: str, lexicon: bool = True) -> list[str]:
    """Lower-case word tokens with (optional) lexicon normalisation and stop-word removal."""
    out: list[str] = []
    for w in re.findall(r"[a-z0-9ऀ-৿]+", text.lower()):
        w = LEXICON.get(w, w) if lexicon else w
        for part in w.split():
            if part not in STOP:
                out.append(part)
    return out


def detect_lang(text: str) -> str:
    words = set(re.findall(r"[a-z]+", text.lower()))
    hi, bn = len(words & HI_MARKERS), len(words & BN_MARKERS)
    if max(hi, bn) == 0:
        return "en"
    return "hi-Latn" if hi > bn else "bn-Latn"


@dataclass
class Query:
    raw: str
    lang: str
    session: str | None
    college: str | None
    state: str | None
    field: str | None  # tuition | hostel | caution | bond_amount | bond_years | unsupported_fee | None
    unknown_entity: bool = False
    exclude_states: list[str] = field(default_factory=list)
    colleges: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    explicit_states: list[str] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)
    aggregate_total: bool = False
    is_menu: bool = False

    @property
    def norm_tokens(self) -> list[str]:
        return tokens(self.raw)


def _has_unknown_college(raw: str, folded: str, words: set[str], known_colleges: list[str]) -> bool:
    if any(re.search(rf"\b{c}\b", folded) for c in UNKNOWN_COLLEGE_CODES):
        return True
    # "AIMS" is a common misspelling of AIIMS; guard against the English verb "aims".
    if re.search(r"\bAIMS\b", raw):
        return True
    if "aims" in words and (
        re.search(r"\b(?:at|in|of|for|from)\s+aims\b", folded)
        or re.search(r"\baims\s+(?:delhi|kalyani|patna|bhopal|jodhpur|rishikesh|raipur|bhubaneswar|nagpur|mangalagiri|gorakhpur|medical|college|hospital|mbbs|fee|fees|hostel|caution|bond|tuition)\b", folded)
    ):
        return True
    return False


def parse_query(q: str) -> Query:
    t = " " + fold(q) + " "
    words = set(re.findall(r"[a-z]+", t))
    # session
    m = re.search(r"(20\d\d)\s*[-/ ]\s*(\d\d)\b", t)
    if m:
        session = f"{m.group(1)}-{m.group(2)}"
    elif re.search(r"last year|previous year|pichhle saal|pichle saal|gato bochor|gata bochor|last session", t):
        session = PREVIOUS_SESSION
    elif re.search(r"next year|agle saal|agla saal|asche bochor|porer bochor", t):
        session = NEXT_SESSION
    else:
        session = CURRENT_SESSION

    # colleges (collect all non-overlapping matches in mention order)
    college_hits: list[tuple[int, str]] = []
    occupied: list[tuple[int, int]] = []
    for alias, code in sorted(COLLEGE_ALIASES.items(), key=lambda kv: -len(kv[0])):
        for cm in re.finditer(rf"\b{re.escape(alias)}\b", t):
            span = (cm.start(), cm.end())
            if any(not (span[1] <= a or span[0] >= b) for a, b in occupied):
                continue
            occupied.append(span)
            college_hits.append((cm.start(), code))
    college_hits.sort(key=lambda x: x[0])
    colleges: list[str] = []
    for _, code in college_hits:
        if code not in colleges:
            colleges.append(code)
    college = colleges[0] if colleges else None
    unknown_entity = _has_unknown_college(q, t, words, colleges)

    # states (explicit non-negated mentions in mention order, plus college-inferred states)
    exclude = [STATE_ALIASES[s] for s in STATE_ALIASES if re.search(rf"\b{re.escape(s)}\b\s+(?:wala|wali)?\s*nahi\b|\bnot\s+{re.escape(s)}\b", t)]
    norm = t
    for k, v in LEXICON.items():
        if v == "west bengal":
            norm = re.sub(rf"\b{re.escape(k)}\b", "west bengal", norm)
    state_hits: list[tuple[int, str]] = []
    state_occupied: list[tuple[int, int]] = []
    for alias in sorted(STATE_ALIASES, key=len, reverse=True):
        st = STATE_ALIASES[alias]
        if st in exclude:
            continue
        for sm in re.finditer(rf"\b{re.escape(alias)}\b", norm):
            span = (sm.start(), sm.end())
            if any(not (span[1] <= a or span[0] >= b) for a, b in state_occupied):
                continue
            state_occupied.append(span)
            state_hits.append((sm.start(), st))
    state_hits.sort(key=lambda x: x[0])
    explicit_states: list[str] = []
    for _, st in state_hits:
        if st not in explicit_states:
            explicit_states.append(st)
    states = list(explicit_states)
    for col in colleges:
        cst = COLLEGE_STATE[col]
        if cst not in states and cst not in exclude:
            states.append(cst)
    state = states[0] if states else None

    # fields / intents
    ntoks = set(tokens(q)) | {LEXICON.get(w, w) for w in words}
    years_q = bool(re.search(r"how many years|kitne saal|koto bochor|service period|period in years|bonded service", t))
    amount_q = bool(words & {"amount", "taka", "rupaye", "rupees", "raashi", "poriman", "money", "penalty"})
    is_menu_q = bool(words & MENU_HINTS) or ("mess" in words and not (words & FEE_WORDS) and "hostel" not in words and "chhatrabas" not in words and "chatrabas" not in words)
    aggregate_total = bool(_AGGREGATE_TOTAL_RE.search(t))

    fields: list[str] = []
    if words & UNSUPPORTED_FEE_QUALIFIERS:
        fields = ["unsupported_fee"]
    elif is_menu_q:
        fields = []
    else:
        if "bond" in ntoks:
            if years_q and amount_q:
                fields.extend(["bond_amount", "bond_years"])
            else:
                fields.append("bond_years" if years_q else "bond_amount")
        if "hostel" in ntoks or ("mess" in words and words & FEE_WORDS):
            fields.append("hostel")
        if "caution" in ntoks or "deposit" in ntoks:
            fields.append("caution")
        if "tuition" in ntoks:
            fields.append("tuition")
        if "fee" in ntoks and not any(f in fields for f in ("tuition", "hostel", "caution")):
            fields.append("tuition")
    field_primary = fields[0] if fields else None

    return Query(
        raw=q, lang=detect_lang(q), session=session, college=college, state=state, field=field_primary,
        unknown_entity=unknown_entity, exclude_states=exclude,
        colleges=colleges, states=states, explicit_states=explicit_states, fields=fields,
        aggregate_total=aggregate_total, is_menu=is_menu_q,
    )
