#!/usr/bin/env python3
"""Minimal MCP stdio server exposing the local knowledge base.

    python3 tools/kb/mcp_server.py [--db data/kb/kb.duckdb]

Speaks newline-delimited JSON-RPC 2.0 on stdin/stdout: initialize, tools/list, tools/call
(``kb_search``; the alias ``kb.search`` is accepted), ping. Every tool result is a JSON string
containing doc_path, heading, line_start, snippet, sha256 and score so answers can cite notes.
Read-only; it never writes the database.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

try:
    from .search import DEFAULT_DB, KB, KBError
except ImportError:  # run as a script
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from search import DEFAULT_DB, KB, KBError

SERVER_INFO = {"name": "agent-lab-kb", "version": "0.1.0"}
PROTOCOL_VERSION = "2025-06-18"
TOOL_NAMES = {"kb_search", "kb.search"}


def tool_definition() -> dict[str, Any]:
    return {
        "name": "kb_search",
        "title": "kb.search",
        "description": "Search the local agent-lab knowledge base (docs, skills, vault notes). "
                       "Returns citable chunks with doc_path, heading, line_start, sha256 and score.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "natural-language or keyword query"},
                "k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
                "mode": {"type": "string", "enum": ["hybrid", "fts", "vector"], "default": "hybrid"},
            },
            "required": ["query"],
        },
    }


def handle_message(message: dict[str, Any], kb_factory=KB, db_path: Path | None = None) -> dict[str, Any] | None:
    if not isinstance(message, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
    msg_id = message.get("id")
    is_notification = "id" not in message
    method = message.get("method")
    params = message.get("params") or {}

    def ok(result: Any) -> dict[str, Any] | None:
        return None if is_notification else {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def err(code: int, text: str) -> dict[str, Any] | None:
        return None if is_notification else {"jsonrpc": "2.0", "id": msg_id,
                                             "error": {"code": code, "message": text}}

    if method == "initialize":
        return ok({
            "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        })
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [tool_definition()]})
    if method == "tools/call":
        name = params.get("name")
        if name not in TOOL_NAMES:
            return err(-32602, f"unknown tool: {name}")
        arguments = params.get("arguments") or {}
        try:
            query = arguments["query"]
            if not isinstance(query, str) or not query.strip():
                raise ValueError("query must be a non-empty string")
            k = int(arguments.get("k", 5))
            mode = arguments.get("mode", "hybrid")
            if mode not in ("hybrid", "fts", "vector"):
                raise ValueError("mode must be hybrid, fts or vector")
            kb = kb_factory(db_path)
            try:
                results = kb.search(query, k=k, mode=mode)
            finally:
                kb.close()
            return ok({"content": [{"type": "text", "text": json.dumps({"query": query, "results": results},
                                                                        sort_keys=True)}]})
        except (KeyError, ValueError, KBError) as exc:
            return ok({"content": [{"type": "text", "text": json.dumps({"error": str(exc)})}], "isError": True})
    return err(-32601, f"method not found: {method}")


def serve(db_path: Path, stdin=None, stdout=None) -> int:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"parse error: {exc}"}}
        else:
            response = handle_message(message, db_path=db_path)
        if response is not None:
            stdout.write(json.dumps(response, sort_keys=True) + "\n")
            stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args(argv)
    return serve(args.db)


if __name__ == "__main__":
    raise SystemExit(main())
