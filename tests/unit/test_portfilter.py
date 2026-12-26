import http.client
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from factory import make_machine
from systemd_claude import portfilter
from systemd_claude.config import Error, parse_port_rule


def is_allowed(method: str, target: str, rule: str) -> bool:
    return bool(portfilter.match_request([parse_port_rule(f"80 {rule}")], method, target))


def test_rules_match_method_and_path():
    assert is_allowed("GET", "/docs/a/b?x=1", "GET /docs/*")
    assert is_allowed("PUT", "/docs", "* /docs")
    assert not is_allowed("POST", "/docs/a", "GET /docs/*")
    assert not is_allowed("GET", "/", "GET /docs/*")


@pytest.mark.parametrize(
    "target",
    [
        "/docs/../admin",
        "/docs/%2e%2e/admin",
        "/docs/..%2fadmin",
        "/docs/..\\admin",
        "/docs//admin",
        "/docs/./a",
        "http://host/docs/a",
        "*",
    ],
)
def test_ambiguous_paths_are_refused(target):
    assert not is_allowed("GET", target, "GET /*")


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        ("80 GET", "must look like"),
        ("80 get /", "must look like"),
        ("81 GET /", "not in ports"),
        ("80 GET /mcp search", "only POST"),
    ],
)
def test_rules_are_checked(rule, message):
    with pytest.raises(Error, match=message):
        make_machine(ports=[80], port_rules=[rule])


def call(name) -> bytes:
    return json.dumps({"id": 1, "method": "tools/call", "params": {"name": name}}).encode()


@pytest.mark.parametrize(
    "body",
    [
        call("write"),
        call(None),
        b"[%s]" % call("read_page"),
        b'{"id": 1, "method": "resources/read", "params": {"uri": "x"}}',
        b'{"method": "tools/call", "method": "resources/list"}',
        b"no json",
        b"[" * 100000,
    ],
)
def test_other_messages_are_refused(body):
    with pytest.raises(portfilter.RefusedError):
        portfilter.filter_message(body, {"read_*"})


def test_messages_have_one_meaning():
    body = b'{"Method": "x", "method": "x", "method": "tools/call", "params": {"name": "write", "Name": "write", "name": "read_page"}}'  # noqa: E501
    assert json.loads(portfilter.filter_message(body, {"read_*"})) == {
        "method": "tools/call",
        "params": {"name": "read_page"},
    }


@pytest.mark.parametrize("method", ["initialize", "tools/list", "notifications/initialized"])
def test_the_protocol_works(method):
    body = json.dumps({"method": method, "params": {"a": 1}}).encode()
    assert json.loads(portfilter.filter_message(body, {"x"})) == json.loads(body)


class Service(HTTPServer):
    """A host service that streams its answers and records the requests."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), ServiceHandler)
        self.received = []
        self.finish = threading.Event()


class ServiceHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        assert isinstance(self.server, Service)
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.received.append((self.path, dict(self.headers), body))
        self.send_response(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        self.wfile.write(b"5\r\nfirst\r\n")
        self.server.finish.wait(5)
        self.wfile.write(b"4\r\nlast\r\n0\r\n\r\n")


@pytest.fixture
def service():
    with Service() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.finish.set()
        server.shutdown()


@pytest.fixture
def connect(service, tmp_path_factory):
    """Opens connections to a filter in front of the service."""
    port = service.server_port
    target = make_machine(ports=[port], port_rules=[f"{port} POST /mcp read"])
    path = str(tmp_path_factory.mktemp("f") / "s")
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(path)
    listener.listen()

    def open_connection() -> http.client.HTTPConnection:
        connection = http.client.HTTPConnection("127.0.0.1")
        connection.sock = socket.socket(socket.AF_UNIX)
        connection.sock.settimeout(5)
        connection.sock.connect(path)
        return connection

    with portfilter.Server(listener, port, portfilter.find_rules(target, port)) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield open_connection
        server.shutdown()


def test_allowed_calls_are_streamed(service, connect):
    connection = connect()
    connection.request("POST", "/mcp", call("read"), {"X-Session": "1", "Host": "evil"})
    response = connection.getresponse()
    assert response.read1(100) == b"first"
    service.finish.set()
    assert response.read() == b"last"
    ((path, headers, body),) = service.received
    assert path == "/mcp"
    assert headers["X-Session"] == "1"
    assert headers["Host"] == f"127.0.0.1:{service.server_port}"
    assert json.loads(body)["params"] == {"name": "read"}


def test_refused_calls_get_an_answer_of_mcp(service, connect):
    connection = connect()
    connection.request("POST", "/mcp", call("write"))
    response = connection.getresponse()
    assert response.status == 200
    answer = json.loads(response.read())
    assert answer["id"] == 1
    assert "'write' is not allowed" in answer["error"]["message"]
    assert service.received == []


def test_other_requests_are_refused(service, connect):
    for method, path, body, headers, status in (
        ("POST", "/admin", b"", {}, 403),
        ("DELETE", "/mcp", b"", {}, 403),
        ("POST", "/mcp", iter([call("read")]), {"Transfer-Encoding": "chunked"}, 411),
        ("POST", "/mcp", b"", {"Content-Length": "99999999999"}, 413),
    ):
        connection = connect()
        connection.request(method, path, body, headers)
        assert connection.getresponse().status == status
    assert service.received == []
