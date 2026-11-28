"""Hybrid retrieval: BM25 + dense (char n-gram LSA) fused with RRF, metadata
filters (session, status, source, entity) and a metadata-aware re-ranker.

The default dense encoder is fully offline (character 3-5-gram TF-IDF projected
to a dense space with truncated SVD). It is robust to Roman-script spelling
variation ("hariyana", "tution"). A neural multilingual encoder can be dropped
in behind the same `encode` interface; see README.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .text import Query, fold, tokens


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    text: str
    doc_type: str
    source_type: str
    college: str | None
    state: str | None
    session: str
    status: str


def load_chunks(path: Path) -> list[Chunk]:
    """Chunk = one section of a document, prefixed with its metadata context so
    a table row ("Tuition fee per year: X") never loses its college/session."""
    docs = json.loads(path.read_text(encoding="utf-8"))
    out: list[Chunk] = []
    for d in docs:
        for i, sec in enumerate(d["sections"]):
            ctx = " | ".join(x for x in (d.get("college"), d.get("state"), d["session"] if d["session"] != "any" else None) if x)
            text = f"[{ctx}] {sec}" if ctx and i > 0 else sec
            out.append(Chunk(f"{d['doc_id']}#{i}", d["doc_id"], text, d["doc_type"], d["source_type"],
                             d.get("college"), d.get("state"), d["session"], d["status"]))
    return out


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.4, b: float = 0.75) -> None:
        self.docs, self.k1, self.b = docs, k1, b
        self.avgdl = sum(map(len, docs)) / max(1, len(docs))
        df: Counter[str] = Counter()
        for d in docs:
            df.update(set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
        self.tf = [Counter(d) for d in docs]

    def scores(self, q: list[str]) -> np.ndarray:
        s = np.zeros(len(self.docs))
        for i, (tf, d) in enumerate(zip(self.tf, self.docs)):
            for t in q:
                if t in tf:
                    f = tf[t]
                    s[i] += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(d) / self.avgdl))
        return s


class CharLSAEncoder:
    """Dense encoder: char n-gram TF-IDF -> truncated SVD (LSA) -> L2-normalised."""

    def __init__(self, dim: int = 64, n_range: tuple[int, int] = (3, 5), lexicon: bool = True) -> None:
        self.dim, self.n_range, self.lexicon = dim, n_range, lexicon

    def _grams(self, text: str) -> Counter[str]:
        t = " " + " ".join(tokens(text, self.lexicon)) + " "
        c: Counter[str] = Counter()
        for n in range(self.n_range[0], self.n_range[1] + 1):
            c.update(t[i:i + n] for i in range(len(t) - n + 1))
        return c

    def fit(self, texts: list[str]) -> "CharLSAEncoder":
        grams = [self._grams(t) for t in texts]
        vocab = sorted({g for c in grams for g in c})
        self.index = {g: i for i, g in enumerate(vocab)}
        df = np.zeros(len(vocab))
        for c in grams:
            for g in c:
                df[self.index[g]] += 1
        self.idf = np.log((1 + len(texts)) / (1 + df)) + 1
        x = self._tfidf(grams)
        _, _, vt = np.linalg.svd(x, full_matrices=False)
        self.proj = vt[: min(self.dim, vt.shape[0])].T
        return self

    def _tfidf(self, grams: list[Counter[str]]) -> np.ndarray:
        x = np.zeros((len(grams), len(self.index)))
        for r, c in enumerate(grams):
            for g, f in c.items():
                j = self.index.get(g)
                if j is not None:
                    x[r, j] = (1 + math.log(f)) * self.idf[j]
        n = np.linalg.norm(x, axis=1, keepdims=True)
        return x / np.where(n == 0, 1, n)

    def encode(self, texts: list[str]) -> np.ndarray:
        z = self._tfidf([self._grams(t) for t in texts]) @ self.proj
        n = np.linalg.norm(z, axis=1, keepdims=True)
        return z / np.where(n == 0, 1, n)


@dataclass
class Hit:
    chunk: Chunk
    score: float


FIELD_TERMS = {
    "tuition": "tuition fee per year", "hostel": "hostel fee", "caution": "caution deposit",
    "bond_amount": "service bond amount", "bond_years": "bonded service period",
}


class HybridRetriever:
    def __init__(self, chunks: list[Chunk], rrf_k: int = 60, lexicon: bool = True, mode: str = "hybrid") -> None:
        """mode: hybrid (BM25 + dense, RRF, metadata re-rank) | bm25 | dense  (ablations for C2)."""
        self.chunks, self.rrf_k, self.lexicon, self.mode = chunks, rrf_k, lexicon, mode
        self.bm25 = BM25([tokens(c.text, lexicon) for c in chunks])
        self.enc = CharLSAEncoder(lexicon=lexicon).fit([c.text for c in chunks])
        self.emb = self.enc.encode([c.text for c in chunks])

    # -- hard filters (metadata) -------------------------------------------------
    @staticmethod
    def allowed(c: Chunk, q: Query) -> bool:
        if c.status != "active" or c.source_type != "official":
            return False                                  # retired or unofficial: never citable
        if c.session != "any" and c.session != q.session:
            return False                                  # session-year filter
        return True

    def search(self, q: Query, k: int = 10, filters: bool = True) -> list[Hit]:
        qtext = q.raw + (" " + FIELD_TERMS[q.field] if q.field in FIELD_TERMS and self.lexicon else "")
        bm = self.bm25.scores(tokens(qtext, self.lexicon))
        dn = self.emb @ self.enc.encode([qtext])[0]
        idx = [i for i, c in enumerate(self.chunks) if not filters or self.allowed(c, q)]
        if not idx:
            return []
        if self.mode in ("bm25", "dense"):
            s = bm if self.mode == "bm25" else dn
            return [Hit(self.chunks[i], float(s[i])) for i in sorted(idx, key=lambda i: -s[i])[:k]]
        rank_bm = {i: r for r, i in enumerate(sorted(idx, key=lambda i: -bm[i]))}
        rank_dn = {i: r for r, i in enumerate(sorted(idx, key=lambda i: -dn[i]))}
        fused = {i: 1 / (self.rrf_k + rank_bm[i] + 1) + 1 / (self.rrf_k + rank_dn[i] + 1) for i in idx}
        # metadata-aware re-rank: reward entity / field agreement
        for i in idx:
            c = self.chunks[i]
            bonus = 0.0
            if q.college and c.college == q.college:
                bonus += 0.012
            if q.state and c.state == q.state:
                bonus += 0.006
            if q.field and q.field.startswith("bond") and c.doc_type == "bond_rule":
                bonus += 0.006
            if q.field in ("tuition", "hostel", "caution") and c.doc_type == "fee_notice":
                bonus += 0.004
            if q.field in FIELD_TERMS and FIELD_TERMS[q.field].split()[0] in fold(c.text):
                bonus += 0.008
            if bm[i] == 0 and dn[i] < 0.15:
                bonus -= 0.02                              # nothing in common with the query
            fused[i] += bonus
        best = sorted(idx, key=lambda i: -fused[i])[:k]
        return [Hit(self.chunks[i], fused[i]) for i in best]

    @staticmethod
    def doc_ranking(hits: list[Hit]) -> list[str]:
        seen: list[str] = []
        for h in hits:
            if h.chunk.doc_id not in seen:
                seen.append(h.chunk.doc_id)
        return seen
