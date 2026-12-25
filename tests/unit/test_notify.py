import json
import socket
import threading
import time

import pytest

from systemd_claude import config, notify
from systemd_claude.config import Machine


@pytest.mark.parametrize(
    ("event", "text"),
    [
        ({"hook_event_name": "Stop", "cwd": "/srv/app"}, "Finished (app)"),
        ({"hook_event_name": "Stop", "background_tasks": [{"id": "1"}]}, None),
        ({"message": "Needs <b>\n you", "cwd": "/srv/app"}, "Needs &lt;b&gt;  you (app)"),
        ({"message": "waiting", "notification_type": "idle_prompt"}, None),
        ({"message": "x" * 999}, "x" * notify.MAX_TEXT),
        (["list"], None),
    ],
)
def test_text(event, text):
    assert notify.build_text(event) == text


def test_settings_cover_both_events():
    assert set(json.loads(notify.render_settings())["hooks"]) == {"Notification", "Stop"}


def wait_until(condition) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_a_request_shows_a_notification(commands, monkeypatch, tmp_path_factory):
    # The directory of tmp_path is too long for a socket
    monkeypatch.setattr(config, "RUNTIME_DIR", tmp_path_factory.mktemp("n"))
    monkeypatch.setattr(notify.signal, "signal", lambda *_: None)
    target = Machine(name="test", distro="nixos", image="x", owner="alice")
    target.exchange.mkdir(parents=True)
    threading.Thread(target=notify.serve, args=[target], daemon=True).start()
    path = target.exchange / notify.SOCKET
    wait_until(path.exists)

    def post(body: bytes) -> bytes:
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(path))
            client.sendall(b"POST / HTTP/1.1\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))
            return client.recv(100)

    assert b" 400 " in post(b"no json")
    assert b" 204 " in post(b'{"hook_event_name": "Stop"}')
    assert b" 204 " in post(b'{"hook_event_name": "Stop"}')
    wait_until(lambda: commands.calls)
    assert len(commands.calls) == 1
    assert commands.calls[0][-5:] == ["Claude Code in test", "Finished", "0", "0", "-1"]
