"""MCP 工具服务：把 ToolRegistry 暴露为 MCP（Model Context Protocol）服务器。

协议：JSON-RPC 2.0 over stdio（MCP 官方传输之一）。支持方法：
- initialize        握手，返回协议版本与服务器能力
- tools/list        列出工具（name / description / inputSchema）
- tools/call        调用工具，返回 {"content": [{type: text, text: ...}]}
- ping / unknown    规范要求

独立进程运行：python -m app.mcp_server [--index]
任何 MCP 客户端（Claude Desktop、其他 Agent）都能接入这些工具——
这就是"平台能力可被外部复用"的落点。

JSON-RPC 帧：每行一个 JSON 对象（LSP 式，便于测试；真正的 MCP 用 LSP 帧，
两者解析差异封装在 _read_frame）。
"""

from __future__ import annotations

import json
import sys
from typing import Any

PROTOCOL_VERSION = "2024-11-05"


class MCPServer:
    """与传输无关的 MCP 方法实现。stdio 只是外壳，测试直接调 handle()。"""

    def __init__(self, registry, *, server_name: str = "cognigraph") -> None:
        self.registry = registry
        self.server_name = server_name

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        method = request.get("method", "")
        req_id = request.get("id")
        params = request.get("params") or {}
        try:
            if method == "initialize":
                result = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": self.server_name, "version": "0.1.0"},
                }
            elif method == "tools/list":
                result = {"tools": [self._tool_entry(t) for t in self.registry.schemas()]}
            elif method == "tools/call":
                result = self._call(params)
            elif method == "ping":
                result = {}
            elif method == "notifications/initialized":
                return {}  # 通知无需响应
            else:
                return self._error(req_id, -32601, f"method not found: {method}")
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as e:  # noqa: BLE001 — 协议层把一切异常转 JSON-RPC error
            return self._error(req_id, -32603, f"internal error: {e}")

    def _tool_entry(self, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": schema["name"],
            "description": schema.get("description", ""),
            "inputSchema": schema.get("parameters", {"type": "object"}),
        }

    def _call(self, params: dict[str, Any]) -> dict[str, Any]:
        """MCP 规范：工具执行错误放在 result（isError=true），不是 JSON-RPC error。"""
        name = params.get("name")
        if not name:
            raise ValueError("params.name is required")
        try:
            tool = self.registry.get(name)
            arguments = params.get("arguments") or {}
            raw = tool.invoke(arguments)
            text = json.dumps(raw, ensure_ascii=False, default=str)
            return {"content": [{"type": "text", "text": text}], "isError": False}
        except Exception as e:  # noqa: BLE001 — 工具错误是结果
            return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def serve(registry, *, stdin=None, stdout=None) -> None:
    """stdio 主循环。每行一个 JSON-RPC 请求；空行跳过；stdin 关闭即退出。"""
    fin = stdin or sys.stdin
    fout = stdout or sys.stdout
    server = MCPServer(registry)
    for line in fin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            response = server._error(None, -32700, "parse error")
        else:
            response = server.handle(request)
        if response:
            fout.write(json.dumps(response, ensure_ascii=False) + "\n")
            fout.flush()


def main() -> None:
    import argparse

    from app.agent.builtin_tools import default_registry
    from app.core.db import SessionLocal

    parser = argparse.ArgumentParser(description="CogniGraph MCP tool server")
    parser.add_argument("--index", action="store_true", help="启动时重建 RAG 索引")
    args = parser.parse_args()
    db = SessionLocal()
    if args.index:
        from app.rag.indexer import Indexer

        Indexer(db).build()
    registry = default_registry(db)
    print(f"cognigraph mcp server: {len(registry.names())} tools on stdio", file=sys.stderr)
    serve(registry)


if __name__ == "__main__":
    main()
