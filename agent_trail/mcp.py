"""MCP 2025-06-18 over newline-delimited JSON-RPC on stdio."""

import json
import math

import relate

from .queries import query_arguments, run_query


VERSION = "2025-06-18"
PATH = {"type": "string", "minLength": 1, "description": "Repository-relative file path."}
TOOLS = {
    "unverified_changes": ("unverified", "Find latest agent changes lacking passing coverage.", {}, []),
    "blast_radius": (
        "blast-radius", "Trace related files, authors, tasks, and tests from a file.",
        {"path": PATH, "hops": {"type": "integer", "minimum": 1, "maximum": 4, "default": 3}}, ["path"],
    ),
    "who_to_ask": ("who-to-ask", "Rank contributors by changes and passing runs for a file.",
                   {"path": PATH}, ["path"]),
    "handoff_brief": ("handoff", "Return recent changes and unresolved failures for a task.",
                      {"task": {"type": "string", "minLength": 1}}, ["task"]),
    "agent_trust": ("trust", "Summarize verified, unverified, and reverted commits by agent.", {}, []),
    "run_cypher": (
        None, "Run a parameterized read-only Cypher query against the trail.",
        {"query": {"type": "string", "minLength": 1}, "params": {"type": "object"}}, ["query"],
    ),
}
ARG_TYPES = {"string": str, "integer": int, "object": dict}


def text_result(payload, *, error=False):
    result = {"content": [{"type": "text", "text": json.dumps(payload, default=str, allow_nan=False)}]}
    if error:
        result["isError"] = True
    return result


def call_tool(db, tool, arguments):
    name, _, properties, required = tool
    payload = {}
    try:
        if not isinstance(arguments, dict) or arguments.keys() - properties.keys():
            raise ValueError("Arguments must be an object with the fields in the tool schema.")
        for key in required:
            if key not in arguments:
                raise ValueError(f"Missing required argument: {key}")
        for key, value in arguments.items():
            expected = properties[key]["type"]
            if type(value) is not ARG_TYPES[expected] or (expected == "string" and not value.strip()):
                raise ValueError(f"{key} must be a non-empty string." if expected == "string"
                                 else f"{key} must be of type {expected}.")
        if name is None:
            statement, params = arguments["query"], arguments.get("params", {})
            payload = {"statement": statement, "parameters": params}
            # Relate's read-only connection enforces this for all Cypher clauses.
            rows = [row.to_dict() for row in db.execute(statement, params).fetchall()]
        else:
            options = {("file" if key == "path" else key): value for key, value in arguments.items()}
            payload = query_arguments(name, **options)
            rows = run_query(db, payload)
        answer = (rows[0] if rows else None) if name == "handoff" else rows
        return text_result({**payload, "answer": answer})
    except (relate.Error, ValueError, TypeError, OverflowError, RecursionError) as exc:
        return text_result({**payload, "error": str(exc)}, error=True)


def rpc_error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle_request(db, request):
    if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
            or not isinstance(request.get("method"), str)):
        return rpc_error(None, -32600, "Invalid Request")
    if "id" not in request:
        # MCP notifications, including notifications/initialized, have no reply.
        return None
    request_id = request["id"]
    if request_id is not None and type(request_id) not in (str, int, float):
        return rpc_error(None, -32600, "Invalid Request")
    method = request["method"]
    params = request.get("params", {})
    if not isinstance(params, dict):
        return rpc_error(request_id, -32602, "Expected object parameters")
    if method == "initialize":
        result = {"protocolVersion": VERSION, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "agent-trail", "version": "2.0.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [
            {"name": name, "description": description, "annotations": {"readOnlyHint": True},
             "inputSchema": {"type": "object", "properties": properties, "required": required,
                             "additionalProperties": False}}
            for name, (_, description, properties, required) in TOOLS.items()
        ]}
    elif method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or name not in TOOLS:
            return rpc_error(request_id, -32602, "Unknown tool")
        result = call_tool(db, TOOLS[name], params.get("arguments", {}))
    else:
        return rpc_error(request_id, -32601, "Method not found")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def invalid_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def finite_float(value):
    number = float(value)
    return number if math.isfinite(number) else invalid_constant(value)


def serve(db, stdin, stdout):
    for line in stdin:
        try:
            request = json.loads(line.decode("utf-8"), parse_constant=invalid_constant, parse_float=finite_float)
        except (ValueError, RecursionError):
            response = rpc_error(None, -32700, "Parse error")
        else:
            response = handle_request(db, request)
        if response is not None:
            stdout.write((json.dumps(response, allow_nan=False) + "\n").encode("utf-8"))
            stdout.flush()
