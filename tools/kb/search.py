#!/usr/bin/env python3
"""Hybrid search over the local knowledge base (DuckDB FTS/BM25 + HNSW vectors, RRF fusion).

    python3 tools/kb/search.py "how does the freeze hard stop work" [--k 5] [--json]

Every result carries doc_path, heading, line_start and the document's sha256 (via kb_docs) so an
answer can cite the note it came from.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from .embed import DIM, embed
except ImportError:  # run as a script
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from embed import DIM, embed

REPO = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB = REPO / "data" / "kb" / "kb.duckdb"
RRF_K = 60


class KBError(RuntimeError):
    """The knowledge base is missing or unreadable; search fails closed."""


class KB:
    def __init__(self, db_path: Path | None = None):
        self.db_path = Path(db_path or DEFAULT_DB)
        if not self.db_path.exists():
            raise KBError(f"knowledge base not found at {self.db_path}; run python3 tools/kb/build_kb.py")
        self._con = None

    @property
    def con(self):
        if self._con is None:
            import duckdb

            con = duckdb.connect(str(self.db_path))
            con.execute("LOAD fts; LOAD vss; SET hnsw_enable_experimental_persistence = true")
            self._con = con
        return self._con

    def close(self) -> None:
        if self._con is not None:
            self._con.close()
            self._con = None

    def _fts(self, query: str, limit: int) -> list[tuple[str, float]]:
        try:
            return [(row[0], float(row[1])) for row in self.con.execute(
                "SELECT chunk_id, score FROM (SELECT *, fts_main_kb_chunks.match_bm25(chunk_id, ?) AS score "
                "FROM kb_chunks) t WHERE score IS NOT NULL ORDER BY score DESC LIMIT ?",
                [query, limit]).fetchall()]
        except Exception:  # noqa: BLE001 - an unparseable FTS query returns no lexical hits
            return []

    def _vector(self, query: str, limit: int) -> list[tuple[str, float]]:
        qvec = embed(query)
        rows = self.con.execute(
            f"SELECT chunk_id, array_cosine_distance(embedding, ?::FLOAT[{DIM}]) AS dist FROM kb_chunks "
            "ORDER BY dist LIMIT ?", [qvec, limit]).fetchall()
        return [(row[0], float(row[1])) for row in rows]

    def search(self, query: str, k: int = 5, mode: str = "hybrid", pool: int = 50) -> list[dict]:
        if not query or not query.strip():
            raise ValueError("query must be non-empty")
        k = max(1, min(int(k), 50))
        pool = max(pool, k * 4)
        scores: dict[str, float] = {}
        ranks: dict[str, dict[str, float]] = {}
        if mode in ("hybrid", "fts"):
            for rank, (chunk_id, score) in enumerate(self._fts(query, pool), 1):
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank)
                ranks.setdefault(chunk_id, {})["fts_rank"] = rank
                ranks[chunk_id]["fts_score"] = round(score, 4)
        if mode in ("hybrid", "vector"):
            for rank, (chunk_id, dist) in enumerate(self._vector(query, pool), 1):
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank)
                ranks.setdefault(chunk_id, {})["vector_rank"] = rank
                ranks[chunk_id]["vector_distance"] = round(dist, 6)
        ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:k]
        if not ordered:
            return []
        ids = [chunk_id for chunk_id, _ in ordered]
        placeholders = ",".join("?" for _ in ids)
        rows = self.con.execute(
            f"SELECT c.chunk_id, c.doc_path, c.heading, c.line_start, c.text, d.sha256 "
            f"FROM kb_chunks c LEFT JOIN kb_docs d USING (doc_path) WHERE c.chunk_id IN ({placeholders})",
            ids).fetchall()
        by_id = {r[0]: r for r in rows}
        results = []
        for chunk_id, score in ordered:
            row = by_id.get(chunk_id)
            if not row:
                continue
            text = " ".join(row[4].split())
            results.append({
                "chunk_id": chunk_id,
                "doc_path": row[1],
                "heading": row[2],
                "line_start": row[3],
                "snippet": text[:320],
                "sha256": row[5],
                "score": round(score, 6),
                **ranks.get(chunk_id, {}),
            })
        return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("query")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--mode", choices=("hybrid", "fts", "vector"), default="hybrid")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        kb = KB(args.db)
        results = kb.search(args.query, k=args.k, mode=args.mode)
    except (KBError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(results, indent=2, sort_keys=True))
    else:
        for i, r in enumerate(results, 1):
            print(f"{i}. {r['doc_path']}:{r['line_start']}  [{r['score']:.4f}]  {r['heading']}")
            print(f"   {r['snippet'][:160]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
