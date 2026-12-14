"""商擎 AI MCP stdio 服务。工具与 Agent 运行时共用 execute_tool。

启动（在 llmlocal 目录）：python mcp_server.py
帧格式：Content-Length 头 + JSON-RPC 2.0。
"""

from __future__ import annotations

import json
import sys

from app.agents.tools import execute_tool, tool_schemas
from app.db import SessionLocal, init_db


def handle_message(msg: dict) -> dict | None:
    method = msg.get("method")
    rid = msg.get("id")
    if method == "notifications/initialized" or rid is None and method != "initialize":
        if method == "notifications/initialized":
            return None
    if method == "initialize":
        result = {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "competitor-radar", "version": "0.1.1"},
        }
    elif method == "tools/list":
        result = {
            "tools": [
                {
                    "name": item["function"]["name"],
                    "description": item["function"]["description"],
                    "inputSchema": item["function"]["parameters"],
                }
                for item in tool_schemas()
            ]
        }
    elif method == "tools/call":
        params = msg.get("params") or {}
        db = SessionLocal()
        try:
            data = execute_tool(db, params.get("name") or "", params.get("arguments") or {})
        finally:
            db.close()
        result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}], "isError": not data.get("ok", False)}
    else:
        if rid is None:
            return None
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _read_message() -> dict | None:
    headers = {}
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            break
        key, _, value = line.decode("utf-8").partition(":")
        headers[key.strip().lower()] = value.strip()
    length = int(headers.get("content-length") or "0")
    if length <= 0:
        return None
    body = sys.stdin.buffer.read(length)
    return json.loads(body.decode("utf-8"))


def _write_message(payload: dict) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
    sys.stdout.buffer.flush()


def main() -> None:
    init_db()
    while True:
        msg = _read_message()
        if msg is None:
            break
        reply = handle_message(msg)
        if reply is not None:
            _write_message(reply)


if __name__ == "__main__":
    main()
