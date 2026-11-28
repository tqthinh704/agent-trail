import json
from queue import Queue
import shutil
import subprocess
import sys
from threading import Thread

import pytest

from agent_trail.cli import DEFAULT_DB, ROOT


@pytest.fixture
def mcp(tmp_path):
    database = tmp_path / "trail.rl"
    shutil.copyfile(DEFAULT_DB, database)
    original = database.read_bytes()
    command = [sys.executable, "-m", "agent_trail", "mcp", "--database", str(database)]
    with subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding="utf-8") as process:
        replies = Queue()

        def read_replies():
            for line in process.stdout:
                replies.put(line)
            replies.put(None)

        reader = Thread(target=read_replies, daemon=True)
        reader.start()
        try:
            yield process.stdin, replies
            process.stdin.close()
            assert process.wait(timeout=10) == 0
            assert process.stderr.read() == ""
            assert replies.get(timeout=10) is None
            assert database.read_bytes() == original
        finally:
            if process.poll() is None:
                process.kill()
            reader.join(timeout=10)


def test_mcp_stdio_tools_and_read_only_store(mcp):
    stdin, replies = mcp
    request_id = 0

    def send(message):
        stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        stdin.flush()

    def request(method, **params):
        nonlocal request_id
        request_id += 1
        send({"id": request_id, "method": method, "params": params})
        response = json.loads(replies.get(timeout=10))
        assert response["jsonrpc"] == "2.0"
        assert response["id"] == request_id
        return response["result"]

    initialized = request("initialize", protocolVersion="2025-06-18", capabilities={},
                          clientInfo={"name": "pytest", "version": "1"})
    assert initialized["protocolVersion"] == "2025-06-18"
    assert initialized["serverInfo"]["name"] == "agent-trail"
    assert "tools" in initialized["capabilities"]
    send({"method": "notifications/initialized"})
    assert request("ping") == {}
    tools = {tool["name"]: tool for tool in request("tools/list")["tools"]}
    assert tools.keys() == {
        "unverified_changes", "blast_radius", "who_to_ask", "handoff_brief", "agent_trust", "run_cypher",
    }
    assert tools["blast_radius"]["inputSchema"]["required"] == ["path"]
    assert all(tool["annotations"]["readOnlyHint"] for tool in tools.values())

    def call(name, *, error=False, **arguments):
        result = request("tools/call", name=name, arguments=arguments)
        assert result.get("isError", False) is error
        content, = result["content"]
        assert content["type"] == "text"
        return json.loads(content["text"])

    unverified = call("unverified_changes")
    assert {row["file"] for row in unverified["answer"]} == {"checkout/audit.py", "checkout/notify.py"}
    assert "MATCH (change:Commit)" in unverified["statement"]
    assert unverified["parameters"] == {}

    blast = call("blast_radius", path="checkout/cart.py", hops=2)
    assert any(row["name"] == "checkout/policy.py" and row["hops"] == 2 for row in blast["answer"])
    assert "*1..2]" in blast["statement"]
    assert "*1..3]" in call("blast_radius", path="checkout/cart.py")["statement"]
    assert "between 1 and 4" in call("blast_radius", path="checkout/cart.py", hops=5, error=True)["error"]

    who = call("who_to_ask", path="checkout/cart.py")
    assert who["answer"][0]["name"] == "Maya Chen"
    handoff = call("handoff_brief", task="TRAIL-303")
    assert handoff["answer"]["last_agent"]["name"] == "Copilot"
    assert "receipt.v2" in handoff["answer"]["failing_tests"][0]["message"]
    trust = call("agent_trust")
    assert trust["answer"][0]["agent"] == "Claude"

    write = "CREATE (:McpWriteProbe)"
    refused = call("run_cypher", query=write, error=True)
    assert refused["statement"] == write
    assert "read-only" in refused["error"].lower()
    assert "read-only" in call("run_cypher", error=True,
                               query="MATCH (n:File) SET n.mcpProbe = true")["error"].lower()
    query = "RETURN $term AS term, 'DELETE' AS literal"
    read = call("run_cypher", query=query, params={"term": "Tệp"})
    assert read == {"statement": query, "parameters": {"term": "Tệp"},
                    "answer": [{"term": "Tệp", "literal": "DELETE"}]}
    assert call("run_cypher", query="MATCH (n:McpWriteProbe) RETURN count(n) AS nodes")["answer"] == [{"nodes": 0}]


def test_mcp_json_rpc_errors_leave_transport_usable(mcp):
    stdin, replies = mcp
    stdin.write('not json\n'
                '{"jsonrpc":"2.0","id":1,"method":"unknown"}\n'
                '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"unknown"}}\n'
                '{"jsonrpc":"2.0","id":3,"method":"ping"}\n')
    stdin.flush()
    responses = [json.loads(replies.get(timeout=10)) for _ in range(4)]
    assert [(response["id"], response["error"]["code"]) for response in responses[:3]] == [
        (None, -32700), (1, -32601), (2, -32602),
    ]
    assert responses[3] == {"jsonrpc": "2.0", "id": 3, "result": {}}
