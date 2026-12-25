"""Deterministic, offline text embeddings for the local knowledge base.

This is a hashed lexical embedder (feature hashing of tokens with signed buckets, L2-normalised).
It needs no model download and is bit-for-bit reproducible, which keeps CI and the golden set
stable. It captures term overlap, not semantics; the ``Embedder`` interface is the seam where a
pinned local ONNX model (for example fastembed with a small bge model) can replace it without
touching the database schema or the search code. The manifest records which embedder built the
index.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

DIM = 256
EMBEDDER_ID = "hashed-lexical-sha256-v1"
TOKEN_RE = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset("""
a an and are as at be been being but by can could did do does done for from had has have having he her
here him his how i if in into is it its itself me might more most must my no nor not of off on once
only or other our out over own same she should so some such than that the their them then there these
they this those through to too under until up very was we were what when where which while who whom
why will with would you your yours via per also yet just if then else each any all one two new use
used using make made may shall within without about above after before between during into out
""".split())


def tokenize(text: str) -> list[str]:
    text = text.lower().replace("_", " ").replace("-", " ").replace("/", " ")
    return [t for t in TOKEN_RE.findall(text) if len(t) > 1 and t not in STOPWORDS]


def embed(text: str) -> list[float]:
    vec = [0.0] * DIM
    counts = Counter(tokenize(text))
    for token, count in counts.items():
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "big") % DIM
        sign = 1.0 if digest[4] & 1 else -1.0
        vec[idx] += sign * (1.0 + math.log(count))
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0:
        vec[0] = 1.0
        return vec
    return [v / norm for v in vec]
