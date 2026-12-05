#!/usr/bin/env python3
"""Small Streamable HTTP client for the YooKassa hackathon MCP endpoint."""

import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

ENDPOINT = "https://mcp.yookassa.ru/hackathon"
READ_TOOLS = {
    "get_payment", "get_payments", "get_payments_list", "get_invoice",
    "get_refund", "get_refunds", "get_refunds_list", "get_receipts",
}


class MCPError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise MCPError("Unexpected HTTP redirect; token was not forwarded")


def load_token():
    token = os.environ.get("YOOKASSA_MCP_TOKEN", "").strip()
    if not token:
        path = Path(os.environ.get(
            "YOOKASSA_MCP_TOKEN_FILE", "~/.config/yookassa/mcp-token"
        )).expanduser()
        try:
            token = path.read_text().strip()
        except OSError as exc:
            raise MCPError(f"Set YOOKASSA_MCP_TOKEN or provide token file: {path}") from exc
    if not token or any(c.isspace() for c in token):
        raise MCPError("MCP token is empty or contains whitespace")
    return token


def validate(value, schema, path="arguments"):
    """Check the simple schema shapes returned by this server, before sending."""
    kind = schema.get("type")
    valid = {
        "object": lambda: isinstance(value, dict),
        "array": lambda: isinstance(value, list),
        "string": lambda: isinstance(value, str),
        "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
        "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": lambda: isinstance(value, bool),
    }
    if kind in valid and not valid[kind]():
        raise MCPError(f"{path}: expected {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise MCPError(f"{path}: unsupported value")
    if kind == "object":
        properties = schema.get("properties", {})
        missing = set(schema.get("required", [])) - value.keys()
        if missing:
            raise MCPError(f"{path}: missing {', '.join(sorted(missing))}")
        unknown = value.keys() - properties.keys()
        if unknown:
            raise MCPError(f"{path}: unsupported fields {', '.join(sorted(unknown))}")
        for key, child in value.items():
            validate(child, properties[key], f"{path}.{key}")
    if kind == "array":
        for bound, compare in [("minItems", lambda a, b: a < b),
                               ("maxItems", lambda a, b: a > b)]:
            if bound in schema and compare(len(value), schema[bound]):
                raise MCPError(f"{path}: violates {bound}={schema[bound]}")
        for i, child in enumerate(value):
            validate(child, schema.get("items", {}), f"{path}[{i}]")
    if kind == "string":
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", float("inf")):
            raise MCPError(f"{path}: invalid length")
    if kind in ("integer", "number"):
        if not schema.get("minimum", float("-inf")) <= value <= schema.get("maximum", float("inf")):
            raise MCPError(f"{path}: outside permitted range")


class Client:
    def __init__(self, token, timeout=30):
        self.token = token
        self.timeout = timeout
        self.session = None
        self.protocol = None
        self.sequence = 0
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, method, params=None, notification=False):
        body = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notification:
            self.sequence += 1
            body["id"] = self.sequence
        headers = {
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        if self.protocol:
            headers["MCP-Protocol-Version"] = self.protocol
        req = urllib.request.Request(
            ENDPOINT, data=json.dumps(body, allow_nan=False).encode(), headers=headers
        )
        try:
            with self.opener.open(req, timeout=self.timeout) as response:
                self.session = response.headers.get("Mcp-Session-Id", self.session)
                if notification and response.status in (202, 204):
                    return None
                if response.headers.get_content_type() == "text/event-stream":
                    message = self.read_sse(response, body.get("id"))
                else:
                    raw = response.read().decode("utf-8")
                    if notification and not raw.strip():
                        return None
                    message = json.loads(raw)
        except urllib.error.HTTPError as exc:
            detail = exc.read(4096).decode("utf-8", errors="replace")
            raise MCPError(f"HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise MCPError(f"Transport failure; no automatic retry: {exc}") from exc
        if notification:
            return None
        if message.get("id") != body["id"]:
            raise MCPError("Unexpected JSON-RPC response id")
        if "error" in message:
            raise MCPError("JSON-RPC error: " + json.dumps(message["error"], ensure_ascii=False))
        if "result" not in message:
            raise MCPError("JSON-RPC response has no result")
        return message["result"]

    @staticmethod
    def read_sse(response, expected_id):
        data = []
        for raw in response:
            line = raw.decode("utf-8").rstrip("\r\n")
            if not line:
                if data:
                    message = json.loads("\n".join(data))
                    if message.get("id") == expected_id:
                        return message
                data = []
            elif line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
        raise MCPError("SSE stream closed before the matching response")

    def initialize(self):
        result = self.request("initialize", {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "yookassa-project-skill", "version": "1.0.0"},
        })
        self.protocol = result["protocolVersion"]
        self.request("notifications/initialized", notification=True)
        return result

    def tools(self):
        items, cursor, seen = [], None, set()
        while True:
            page = self.request("tools/list", {"cursor": cursor} if cursor else {})
            items.extend(page.get("tools", []))
            cursor = page.get("nextCursor")
            if not cursor:
                return items
            if cursor in seen:
                raise MCPError("Server repeated tools/list cursor")
            seen.add(cursor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("tools", help="Discover current tools (does not create operations)")
    schema = sub.add_parser("schema", help="Fetch live input/output schema")
    schema.add_argument("name")
    call = sub.add_parser("call", help="Call one discovered tool; no automatic retries")
    call.add_argument("name")
    args = call.add_mutually_exclusive_group()
    args.add_argument("--args", default="{}", help="JSON object with tool arguments")
    args.add_argument("--args-file", help="UTF-8 JSON file, or - for stdin")
    call.add_argument("--execute", action="store_true", help="Allow a user-authorized mutation")
    opts = parser.parse_args()
    token = ""
    try:
        # Reject unintended writes before connecting or loading secrets.
        if opts.command == "call" and opts.name not in READ_TOOLS and not opts.execute:
            raise MCPError("Mutation requires --execute and a concrete user instruction")
        token = load_token()
        client = Client(token)
        info = client.initialize()
        available = client.tools()
        if opts.command == "tools":
            output = {"endpoint": ENDPOINT, "serverInfo": info.get("serverInfo"), "tools": [
                {"name": t["name"], "required": t["inputSchema"].get("required", []),
                 "parameters": list(t["inputSchema"].get("properties", {}))}
                for t in available
            ]}
        else:
            tool = next((t for t in available if t["name"] == opts.name), None)
            if tool is None:
                raise MCPError("Tool not advertised; run tools and use the exact live name")
            if opts.command == "schema":
                output = tool
            else:
                raw = opts.args
                if opts.args_file:
                    raw = sys.stdin.read() if opts.args_file == "-" else Path(opts.args_file).read_text()
                arguments = json.loads(raw)
                validate(arguments, tool["inputSchema"])
                output = client.request("tools/call", {"name": opts.name, "arguments": arguments})
                if output.get("isError"):
                    raise MCPError("Tool failed: " + json.dumps(output, ensure_ascii=False))
        print(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False).replace(token, "[REDACTED]"))
        return 0
    except (MCPError, ValueError, OSError, KeyError) as exc:
        message = str(exc)
        if token:
            message = message.replace(token, "[REDACTED]")
        print(message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
