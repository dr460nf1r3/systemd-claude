"""Passes only allowed HTTP requests and MCP tools on to a port of the host.

The requests come from the machine. The service never sees their original form, only what this
filter has understood, so that both cannot read a request differently.
"""

import json
import signal
import socket
import sys
from contextlib import closing, suppress
from fnmatch import fnmatchcase
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingMixIn, UnixStreamServer
from typing import Any, cast
from urllib.parse import unquote

from .config import Error, Machine, PortRule, parse_port_rule

# First file descriptor that systemd passes to an activated service
LISTEN_FD = 3
MAX_REQUEST = 16 * 1024 * 1024
CONNECT_TIMEOUT = 10
MESSAGE_KEYS = ("jsonrpc", "id", "method", "params", "result", "error")
CALL_KEYS = ("name", "arguments", "_meta")
# Everything else, such as reading resources, could return the data that a refused tool returns
MCP_METHODS = ("initialize", "ping", "tools/list")
DROPPED_HEADERS = (
    "connection",
    "content-length",
    "expect",
    "host",
    "keep-alive",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "x-http-method",
    "x-http-method-override",
    "x-method-override",
)


class RefusedError(Exception):
    pass


def find_rules(machine: Machine, port: int) -> list[PortRule]:
    rules = [parse_port_rule(text) for text in machine.port_rules]
    return [rule for rule in rules if rule.port == port]


def match_request(rules: list[PortRule], method: str, target: str) -> list[PortRule]:
    path = target.partition("?")[0]
    decoded = unquote(path)
    is_ambiguous = "%2f" in path.lower() or "\\" in decoded or "//" in decoded
    if not path.startswith("/") or is_ambiguous or {".", ".."} & set(decoded.split("/")):
        return []
    return [
        rule for rule in rules if rule.method in ("*", method) and fnmatchcase(decoded, rule.path)
    ]


def _parse_message(body: bytes) -> dict[str, Any]:
    try:
        message = json.loads(body)
    except (ValueError, RecursionError) as error:
        raise RefusedError("the request is not JSON") from error
    if not isinstance(message, dict):
        raise RefusedError("only single MCP messages are allowed")
    return message


def filter_message(body: bytes, tools: set[str]) -> bytes:
    """Checks a message of MCP and returns it in a form that has only one meaning."""
    message = _parse_message(body)
    message = {key: message[key] for key in MESSAGE_KEYS if key in message}
    method = message.get("method")
    if method == "tools/call":
        params = message.get("params")
        params = params if isinstance(params, dict) else {}
        name = params.get("name")
        if not (isinstance(name, str) and any(fnmatchcase(name, tool) for tool in tools)):
            raise RefusedError(f"the tool {name!r} is not allowed")
        message["params"] = {key: params[key] for key in CALL_KEYS if key in params}
    elif method is not None and not (
        method in MCP_METHODS or str(method).startswith("notifications/")
    ):
        raise RefusedError(f"the MCP method {method!r} is not allowed")
    return json.dumps(message).encode()


def render_refusal(body: bytes, reason: str) -> bytes | None:
    """The answer to a refused MCP request, or None if it is not one."""
    try:
        message = _parse_message(body)
    except RefusedError:
        return None
    if not isinstance(message.get("id"), (str, int)):
        return None
    error = {"code": -32600, "message": f"Refused by the host: {reason}"}
    return json.dumps({"jsonrpc": "2.0", "id": message["id"], "error": error}).encode()


class Server(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True

    def __init__(self, listener: socket.socket, port: int, rules: list[PortRule]) -> None:
        super().__init__("", Handler, bind_and_activate=False)
        self.socket.close()
        self.socket = listener
        self.port = port
        self.rules = rules


class Handler(BaseHTTPRequestHandler):
    # Ends every response with the connection, so streams need no encoding
    protocol_version = "HTTP/1.1"

    def __getattr__(self, name: str) -> Any:
        # The base class looks up do_<method>, and the rules decide about the method
        if name.startswith("do_"):
            return self._handle
        raise AttributeError(name)

    @property
    def _filter(self) -> Server:
        return cast("Server", self.server)

    def _handle(self) -> None:
        self.close_connection = True
        rules = match_request(self._filter.rules, self.command, self.path)
        if not rules:
            self._refuse(403, "this request is not allowed")
            return
        size = self.headers.get("Content-Length", "0")
        if self.headers.get("Transfer-Encoding") or not (size.isascii() and size.isdigit()):
            self._refuse(411, "the request needs a Content-Length")
            return
        if int(size) > MAX_REQUEST:
            self._refuse(413, "the request is too large")
            return
        body = self.rfile.read(int(size))
        if all(rule.tools for rule in rules):
            try:
                body = filter_message(body, {tool for rule in rules for tool in rule.tools})
            except RefusedError as error:
                answer = render_refusal(body, str(error))
                self._refuse(200 if answer else 403, str(error), answer)
                return
        self._forward(body)

    def _refuse(self, status: int, reason: str, answer: bytes | None = None) -> None:
        self.log_message("refused: %s", reason)
        content = answer or f"systemd-claude: {reason}\n".encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json" if answer else "text/plain")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def _forward(self, body: bytes) -> None:
        connection = HTTPConnection("127.0.0.1", self._filter.port, timeout=CONNECT_TIMEOUT)
        headers = {
            name: value
            for name, value in self.headers.items()
            if name.lower() not in DROPPED_HEADERS
        }
        try:
            connection.connect()
            # Event streams can be silent for any time
            connection.sock.settimeout(None)
            connection.request(self.command, self.path, body or None, headers)
            response = connection.getresponse()
        except (OSError, HTTPException, ValueError) as error:
            connection.close()
            self._refuse(502, f"no answer from port {self._filter.port}: {error}")
            return
        with closing(connection), response, suppress(ConnectionError):
            self.send_response_only(response.status, response.reason)
            for name, value in response.getheaders():
                if name.lower() not in ("connection", "keep-alive", "transfer-encoding"):
                    self.send_header(name, value)
            self.send_header("Connection", "close")
            self.end_headers()
            while chunk := response.read1(65536):
                self.wfile.write(chunk)

    def address_string(self) -> str:
        return "machine"


def serve(machine: Machine, port: int) -> None:
    rules = find_rules(machine, port)
    if not rules:
        raise Error(f"port {port} has no rules")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    Server(socket.socket(fileno=LISTEN_FD), port, rules).serve_forever()
