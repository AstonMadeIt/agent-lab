"""Tests for the local knowledge base (DuckDB FTS + HNSW, hybrid search, MCP stdio server).

Run: python3 -m unittest tests.test_kb -v
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

from tools.kb import build_kb, embed, mcp_server, search  # noqa: E402


def write_corpus(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "freeze.md").write_text(
        "---\ntitle: Freeze Protocol\n---\n\n# Freeze Protocol\n\n"
        "## Timing\n\nHard stop is start_utc minus 10 minutes. If wall clock is past the hard stop "
        "and no receipt exists, do not freeze. Missed freezes are never back-filled.\n\n"
        "## Receipts\n\nA freeze receipt is write-once and read back after saving.\n",
        encoding="utf-8",
    )
    (root / "vault.md").write_text(
        "# Vault Ops\n\n## Retrieval ladder\n\nBefore acting, read the lab note, the newest handoff, "
        "then decisions and sources. Cite the note paths you used.\n",
        encoding="utf-8",
    )
    ignored = root / "data"
    ignored.mkdir()
    (ignored / "derived.md").write_text("# Should Not Appear\n\nderived artifact\n", encoding="utf-8")
    return root


class ChunkingTest(unittest.TestCase):
    def test_frontmatter_title_and_heading_stack(self):
        meta, body_start = build_kb.parse_frontmatter("---\ntitle: My Note\nstatus: open\n---\n# Heading\nbody")
        self.assertEqual(meta["title"], "My Note")
        self.assertEqual(body_start, 4)
        chunks = build_kb.chunk_markdown("# Top\nintro text\n## Child\nchild text\n### Grand\nleaf text")
        headings = [c["heading"] for c in chunks]
        self.assertEqual(headings, ["Top", "Top > Child", "Top > Child > Grand"])
        self.assertEqual(chunks[0]["line_start"], 1)

    def test_frontmatter_without_title_falls_back_to_h1(self):
        meta, _ = build_kb.parse_frontmatter("---\nstatus: open\n---\n# Real Title\ntext")
        self.assertIsNone(meta.get("title"))
        self.assertEqual(build_kb.doc_title("# Real Title\ntext", meta, "stem"), "Real Title")

    def test_iter_markdown_skips_excluded_dirs(self):
        with tempfile.TemporaryDirectory() as d:
            root = write_corpus(Path(d) / "corpus")
            found = [p.name for p in build_kb.iter_markdown(root)]
            self.assertEqual(found, ["freeze.md", "vault.md"])
            self.assertEqual(build_kb.parse_root_args(["a=/tmp/x"]), [("a", Path("/tmp/x"))])
            with self.assertRaises(ValueError):
                build_kb.parse_root_args(["no-equals"])

    def test_embedder_is_deterministic_and_normalised(self):
        a = embed.embed("freeze hard stop receipt")
        b = embed.embed("freeze hard stop receipt")
        self.assertEqual(a, b)
        self.assertEqual(len(a), embed.DIM)
        norm = sum(v * v for v in a) ** 0.5
        self.assertAlmostEqual(norm, 1.0, places=6)
        self.assertEqual(sum(v * v for v in embed.embed("")), 1.0)


class KnowledgeBaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = write_corpus(Path(cls.tmp.name) / "corpus")
        cls.db = Path(cls.tmp.name) / "kb.duckdb"
        cls.manifest = build_kb.build([("corpus", cls.root)], cls.db)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_build_manifest_and_tables(self):
        self.assertEqual(self.manifest["schema"], "agent-lab/kb-manifest/v1")
        self.assertEqual(self.manifest["embedder"], embed.EMBEDDER_ID)
        self.assertEqual(self.manifest["docs"], 2)
        self.assertGreaterEqual(self.manifest["chunks"], 4)
        manifest_file = self.db.with_suffix(".manifest.json")
        self.assertEqual(json.loads(manifest_file.read_text()), self.manifest)
        import duckdb

        with duckdb.connect(str(self.db), read_only=True) as con:
            docs = dict(con.execute("SELECT doc_path, sha256 FROM kb_docs").fetchall())
            self.assertEqual(set(docs), {"corpus/freeze.md", "corpus/vault.md"})
            chunks = con.execute("SELECT count(*) FROM kb_chunks").fetchone()[0]
            self.assertEqual(chunks, self.manifest["chunks"])
            self.assertFalse(con.execute(
                "SELECT count(*) FROM kb_docs WHERE doc_path LIKE '%derived%'").fetchone()[0])

    def test_hybrid_search_returns_citable_chunks(self):
        kb = search.KB(self.db)
        try:
            hits = kb.search("hard stop missed freeze never back-filled", k=3)
            self.assertTrue(hits)
            self.assertEqual(hits[0]["doc_path"], "corpus/freeze.md")
            self.assertEqual(hits[0]["heading"], "Freeze Protocol > Timing")
            self.assertGreaterEqual(hits[0]["line_start"], 1)
            self.assertEqual(len(hits[0]["sha256"]), 64)
            self.assertIn("score", hits[0])
            self.assertIn("snippet", hits[0])
            ladder = kb.search("retrieval ladder cite note paths", k=2, mode="fts")
            self.assertEqual(ladder[0]["doc_path"], "corpus/vault.md")
            vec = kb.search("write once receipt", k=2, mode="vector")
            self.assertEqual(vec[0]["doc_path"], "corpus/freeze.md")
        finally:
            kb.close()

    def test_search_fails_closed_on_missing_db_and_empty_query(self):
        with self.assertRaises(search.KBError):
            search.KB(Path(self.tmp.name) / "missing.duckdb")
        kb = search.KB(self.db)
        try:
            with self.assertRaises(ValueError):
                kb.search("   ")
            self.assertEqual(kb.search("zzzz-nothing-matches", k=3, mode="fts"), [])
        finally:
            kb.close()

    def test_cli_build_and_search_json(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "cli.duckdb"
            built = subprocess.run(
                [sys.executable, str(REPO / "tools" / "kb" / "build_kb.py"), "--db", str(db),
                 "--root", f"corpus={self.root}", "--no-siblings"],
                capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            self.assertEqual(json.loads(built.stdout)["docs"], 2)
            found = subprocess.run(
                [sys.executable, str(REPO / "tools" / "kb" / "search.py"),
                 "hard stop missed freeze", "--db", str(db), "--k", "2", "--json"],
                capture_output=True, text=True)
            self.assertEqual(found.returncode, 0, found.stderr)
            results = json.loads(found.stdout)
            self.assertEqual(results[0]["doc_path"], "corpus/freeze.md")
            missing = subprocess.run(
                [sys.executable, str(REPO / "tools" / "kb" / "search.py"), "x", "--db", str(Path(d) / "nope.db")],
                capture_output=True, text=True)
            self.assertEqual(missing.returncode, 1)
            self.assertIn("knowledge base not found", missing.stderr)


class McpServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = write_corpus(Path(cls.tmp.name) / "corpus")
        cls.db = Path(cls.tmp.name) / "kb.duckdb"
        build_kb.build([("corpus", cls.root)], cls.db)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def rpc(self, message):
        return mcp_server.handle_message(message, db_path=self.db)

    def test_initialize_list_and_call(self):
        init = self.rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                         "params": {"protocolVersion": "2025-06-18"}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "agent-lab-kb")
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("tools", init["result"]["capabilities"])
        self.assertIsNone(self.rpc({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        listing = self.rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = listing["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["kb_search"])
        self.assertEqual(tools[0]["title"], "kb.search")
        self.assertEqual(tools[0]["inputSchema"]["required"], ["query"])
        for name in ("kb_search", "kb.search"):
            call = self.rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                             "params": {"name": name, "arguments": {"query": "freeze hard stop", "k": 2}}})
            self.assertNotIn("isError", call["result"])
            payload = json.loads(call["result"]["content"][0]["text"])
            self.assertEqual(payload["query"], "freeze hard stop")
            self.assertEqual(payload["results"][0]["doc_path"], "corpus/freeze.md")
            self.assertEqual(len(payload["results"][0]["sha256"]), 64)

    def test_errors_are_reported_not_raised(self):
        unknown = self.rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                            "params": {"name": "shell", "arguments": {"query": "x"}}})
        self.assertEqual(unknown["error"]["code"], -32602)
        missing_query = self.rpc({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                  "params": {"name": "kb_search", "arguments": {}}})
        self.assertTrue(missing_query["result"]["isError"])
        bad_mode = self.rpc({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                             "params": {"name": "kb_search",
                                        "arguments": {"query": "x", "mode": "semantic"}}})
        self.assertTrue(bad_mode["result"]["isError"])
        unknown_method = self.rpc({"jsonrpc": "2.0", "id": 7, "method": "resources/list"})
        self.assertEqual(unknown_method["error"]["code"], -32601)
        bad_request = self.rpc(["not", "an", "object"])
        self.assertEqual(bad_request["error"]["code"], -32600)
        self.assertIsNone(self.rpc({"jsonrpc": "2.0", "method": "unknown-notification"}))

    def test_stdio_round_trip_newline_delimited(self):
        lines = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {"name": "kb.search", "arguments": {"query": "retrieval ladder"}}}),
            "not json",
        ]) + "\n"
        out = io.StringIO()
        mcp_server.serve(self.db, stdin=io.StringIO(lines), stdout=out)
        responses = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([r.get("id") for r in responses], [1, 2, None])
        self.assertEqual(responses[-1]["error"]["code"], -32700)
        payload = json.loads(responses[1]["result"]["content"][0]["text"])
        self.assertEqual(payload["results"][0]["doc_path"], "corpus/vault.md")


if __name__ == "__main__":
    unittest.main()
