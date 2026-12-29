"""MCP Server：JSON-RPC 2.0 工具暴露 + stdio 子进程端到端。"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.agent.builtin_tools import default_registry
from app.agent.tools import ToolRegistry, tool
from app.mcp_server import MCPServer


@pytest.fixture
def registry():
    reg = ToolRegistry()

    @tool(name="echo", description="原样返回")
    def echo(text: str) -> dict:
        """回显。

        :param text: 任意文本
        """
        return {"echoed": text}

    @tool(name="always_fails", description="总是失败")
    def always_fails() -> dict:
        raise ValueError("boom")

    reg.register(echo)
    reg.register(always_fails)
    return reg


def test_initialize(registry):
    server = MCPServer(registry)
    r = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r["id"] == 1
    assert r["result"]["protocolVersion"] == "2024-11-05"
    assert r["result"]["serverInfo"]["name"] == "cognigraph"
    assert r["result"]["capabilities"]["tools"]["listChanged"] is False


def test_tools_list_matches_registry_schemas(registry):
    server = MCPServer(registry)
    tools = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    assert {t["name"] for t in tools} == {"echo", "always_fails"}
    echo = next(t for t in tools if t["name"] == "echo")
    assert echo["inputSchema"]["type"] == "object"
    assert "text" in echo["inputSchema"]["properties"]


def test_tools_call_success_and_schema_error(registry):
    server = MCPServer(registry)
    r = server.handle(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "echo", "arguments": {"text": "hi"}}}
    )
    assert r["result"]["isError"] is False
    assert json.loads(r["result"]["content"][0]["text"]) == {"echoed": "hi"}
    # 参数不合法 → isError true + 错误文本（不是 JSON-RPC error，是工具级错误）
    r2 = server.handle(
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "echo", "arguments": {"wrong": 1}}}
    )
    assert r2["result"]["isError"] is True  # 工具级错误走 isError（MCP 规范），不是协议错误
    assert "invalid arguments" in r2["result"]["content"][0]["text"]


def test_unknown_tool_and_method(registry):
    server = MCPServer(registry)
    # 未知工具：工具级错误（isError），不是协议错误
    r = server.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "nope"}})
    assert r["result"]["isError"] is True and "unknown tool" in r["result"]["content"][0]["text"]
    # 未知方法：协议错误
    r2 = server.handle({"jsonrpc": "2.0", "id": 6, "method": "resources/list"})
    assert r2["error"]["code"] == -32601
    # 通知（无 id）返回空 → 不应写出
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) == {}


def test_default_registry_via_server(db):
    """真实工具集经 MCP 暴露：calculator 调用成功。"""
    reg = default_registry()
    server = MCPServer(reg)
    r = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "calculator", "arguments": {"expression": "6*7"}},
        }
    )
    assert json.loads(r["result"]["content"][0]["text"])["value"] == 42


def test_stdio_subprocess_end_to_end(db):
    """真实子进程：stdin 喂 JSON-RPC 行，stdout 读响应。"""
    script = (
        "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "calculator", "arguments": {"expression": "2+3"}},
                    }
                ),
            ]
        )
        + "\n"
    )
    # 环境继承本机（Windows 需要 SystemRoot/PATH 等，剥离会导致 Python 子进程初始化失败），
    # 只覆盖本项目相关变量；两端显式 UTF-8，避免 GBK locale 下解码错乱。
    env = os.environ.copy()
    env["CG_DATABASE_URL"] = "sqlite:///:memory:"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, "-m", "app.mcp_server"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        cwd=str(Path(__file__).resolve().parents[1]),
        env=env,
    )
    lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
    assert len(lines) == 3  # 通知无响应
    assert lines[0]["result"]["serverInfo"]["name"] == "cognigraph"
    tools = lines[1]["result"]["tools"]
    assert "calculator" in {t["name"] for t in tools}
    call = json.loads(lines[2]["result"]["content"][0]["text"])
    assert call["value"] == 5
    assert proc.returncode == 0
