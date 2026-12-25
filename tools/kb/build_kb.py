#!/usr/bin/env python3
"""Build the local knowledge base: markdown from agent-lab, skills and the vaults into DuckDB.

    python3 tools/kb/build_kb.py [--db data/kb/kb.duckdb] [--root LABEL=PATH ...] [--no-siblings]

Tables: kb_docs(path, title, sha256, chars, line_count) and kb_chunks(chunk_id, doc_path, title,
heading, line_start, text, embedding FLOAT[256]). Creates a DuckDB FTS (BM25) index and an HNSW
vector index. Rebuilds deterministically; writes a manifest next to the database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

try:
    from .embed import DIM, EMBEDDER_ID, embed
except ImportError:  # run as a script
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from embed import DIM, EMBEDDER_ID, embed

REPO = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB = REPO / "data" / "kb" / "kb.duckdb"
EXCLUDE_PARTS = {".git", ".venv", ".agents", "node_modules", "__pycache__", "data", "artifacts", "state",
                 "site", "freeze", "scores", ".pytest_cache", ".ruff_cache"}
MAX_CHARS = 1200


def default_roots(repo: Path | None = None, include_siblings: bool = True) -> list[tuple[str, Path]]:
    repo = (repo or REPO).resolve()
    roots: list[tuple[str, Path]] = [("agent-lab", repo)]
    if include_siblings:
        workspace = Path(os.environ.get("AGENT_LAB_WORKSPACE", str(Path.home() / "agent-lab-workspace")))
        for label, path in (
            ("skills", workspace / "agent-lab-skills" / "skills"),
            ("vault", workspace / "agent-lab-vault"),
            ("gauntlet-vault", workspace / "agent-lab-vault-gauntlet"),
            ("holiday-gauntlet", Path.home() / "holiday-gauntlet"),
        ):
            if path.exists():
                roots.append((label, path))
    return roots


def iter_markdown(root: Path) -> list[Path]:
    if root.is_file():
        return [root] if root.suffix.lower() == ".md" else []
    found = []
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDE_PARTS)
        for name in sorted(files):
            if name.lower().endswith(".md"):
                found.append(Path(base) / name)
    return found


def parse_frontmatter(text: str) -> tuple[dict[str, str], int]:
    meta: dict[str, str] = {}
    if not text.startswith("---"):
        return meta, 0
    lines = text.splitlines()
    end = None
    for i, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            end = i
            break
    if end is None:
        return meta, 0
    for line in lines[1:end]:
        if ":" in line and not line.startswith((" ", "\t", "-")):
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip().strip('"').strip("'")
    return meta, end + 1


def doc_title(text: str, meta: dict[str, str], fallback: str) -> str:
    if meta.get("title"):
        return meta["title"]
    for line in text.splitlines():
        match = re.match(r"^#\s+(.+)$", line.strip())
        if match:
            return match.group(1).strip()
    return fallback


HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def chunk_markdown(text: str, max_chars: int = MAX_CHARS) -> list[dict]:
    lines = text.splitlines()
    chunks: list[dict] = []
    stack: list[tuple[int, str]] = []
    buf: list[str] = []
    buf_heading = ""
    buf_start = 1
    buf_len = 0

    def flush() -> None:
        nonlocal buf, buf_len
        content = "\n".join(buf).strip()
        if content:
            chunks.append({"heading": buf_heading, "text": content, "line_start": buf_start})
        buf = []
        buf_len = 0

    for lineno, line in enumerate(lines, 1):
        match = HEADING_RE.match(line.strip())
        if match:
            if buf:
                flush()
            level = len(match.group(1))
            title = match.group(2).strip()
            stack = [(lv, t) for lv, t in stack if lv < level] + [(level, title)]
            buf_heading = " > ".join(t for _, t in stack)
            buf_start = lineno
        if not buf:
            buf_start = lineno if not match else lineno
        buf.append(line)
        buf_len += len(line) + 1
        if buf_len >= max_chars and not match:
            # Prefer a paragraph boundary when one is nearby, otherwise split at max_chars.
            flush()
            if stack:
                buf_heading = " > ".join(t for _, t in stack)
    flush()
    return chunks


def build(roots: list[tuple[str, Path]], db_path: Path) -> dict:
    import duckdb

    docs: list[dict] = []
    chunks: list[dict] = []
    for label, root in roots:
        root = Path(root)
        if not root.exists():
            continue
        base = root if root.is_dir() else root.parent
        for path in iter_markdown(root):
            rel = path.relative_to(base).as_posix()
            doc_path = f"{label}/{rel}"
            raw = path.read_bytes()
            text = raw.decode("utf-8", errors="replace")
            meta, _ = parse_frontmatter(text)
            title = doc_title(text, meta, path.stem)
            sha = hashlib.sha256(raw).hexdigest()
            docs.append({"doc_path": doc_path, "title": title, "sha256": sha, "chars": len(text),
                         "line_count": len(text.splitlines())})
            for idx, chunk in enumerate(chunk_markdown(text)):
                chunks.append({
                    "chunk_id": f"{doc_path}#{idx}",
                    "doc_path": doc_path,
                    "title": title,
                    "heading": chunk["heading"] or title,
                    "line_start": chunk["line_start"],
                    "text": chunk["text"],
                    "embedding": embed(f"{title}\n{chunk['heading']}\n{chunk['text']}"),
                })
    docs.sort(key=lambda d: d["doc_path"])
    chunks.sort(key=lambda c: c["chunk_id"])

    db_path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", ".wal"):
        p = Path(str(db_path) + suffix)
        if p.exists():
            p.unlink()
    with duckdb.connect(str(db_path)) as con:
        con.execute("INSTALL fts; LOAD fts; INSTALL vss; LOAD vss;")
        con.execute(f"""
            CREATE TABLE kb_docs (
                doc_path VARCHAR PRIMARY KEY, title VARCHAR, sha256 VARCHAR, chars BIGINT, line_count BIGINT
            )""")
        con.execute(f"""
            CREATE TABLE kb_chunks (
                chunk_id VARCHAR PRIMARY KEY, doc_path VARCHAR, title VARCHAR, heading VARCHAR,
                line_start BIGINT, text VARCHAR, embedding FLOAT[{DIM}]
            )""")
        if docs:
            con.executemany("INSERT INTO kb_docs VALUES (?, ?, ?, ?, ?)",
                            [(d["doc_path"], d["title"], d["sha256"], d["chars"], d["line_count"]) for d in docs])
        if chunks:
            con.executemany("INSERT INTO kb_chunks VALUES (?, ?, ?, ?, ?, ?, ?)",
                            [(c["chunk_id"], c["doc_path"], c["title"], c["heading"], c["line_start"],
                              c["text"], c["embedding"]) for c in chunks])
            con.execute("PRAGMA create_fts_index('kb_chunks', 'chunk_id', 'text', overwrite=1)")
            con.execute("SET hnsw_enable_experimental_persistence = true")
            con.execute("CREATE INDEX kb_chunks_vec ON kb_chunks USING HNSW (embedding)")
    source_sha = hashlib.sha256(
        json.dumps([[d["doc_path"], d["sha256"]] for d in docs], separators=(",", ":")).encode()
    ).hexdigest()
    manifest = {
        "schema": "agent-lab/kb-manifest/v1",
        "built_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "embedder": EMBEDDER_ID,
        "dim": DIM,
        "docs": len(docs),
        "chunks": len(chunks),
        "roots": [{"label": label, "path": str(path)} for label, path in roots if Path(path).exists()],
        "source_sha256": source_sha,
    }
    manifest_path = db_path.with_suffix(".manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def parse_root_args(items: list[str] | None) -> list[tuple[str, Path]] | None:
    if not items:
        return None
    roots = []
    for item in items:
        if "=" not in item:
            raise ValueError(f"--root must be LABEL=PATH, got {item!r}")
        label, path = item.split("=", 1)
        roots.append((label, Path(path).expanduser()))
    return roots


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--root", action="append", help="LABEL=PATH to index (repeatable); default: local + siblings")
    parser.add_argument("--no-siblings", action="store_true", help="index only this repo's markdown (CI mode)")
    args = parser.parse_args(argv)
    try:
        roots = parse_root_args(args.root) or default_roots(include_siblings=not args.no_siblings)
        manifest = build(roots, args.db)
    except Exception as exc:  # noqa: BLE001 - CLI reports loudly
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
