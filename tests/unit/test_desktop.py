from io import BytesIO

import pytest

from systemd_claude import desktop
from systemd_claude.config import Error, Machine


@pytest.fixture
def target(host) -> Machine:
    machine = Machine(
        name="test", distro="nixos", image="x", owner="alice", window_size="800x600", window_scale=2
    )
    machine.exchange.mkdir(parents=True)
    return machine


def test_headless_start_needs_no_socket(target, commands):
    commands.failing.append("is-active")
    desktop.start(target, headless=True)
    assert target.desktop_environment.read_text() == (
        "KWIN_ARGUMENTS=--virtual --width 800 --height 600 --scale 2\n"
    )
    assert commands.lines()[-1].endswith("--user start systemd-claude-desktop.service")


def test_a_window_replaces_the_headless_desktop(target, commands):
    target.desktop_environment.write_text(desktop.render_environment(target, headless=True))
    desktop.start(target, headless=False)
    assert [line.split()[4] for line in commands.lines()] == ["is-active", "stop", "start"]
    assert "WAYLAND_DISPLAY" in target.desktop_environment.read_text()


def test_an_open_window_is_kept(target, commands):
    target.desktop_environment.write_text(desktop.render_environment(target, headless=False))
    desktop.start(target, headless=True)
    desktop.start(target, headless=False)
    assert all("is-active" in line for line in commands.lines())


@pytest.mark.parametrize("values", [{"window_size": "big"}, {"window_scale": 9}])
def test_rejects_windows(values):
    with pytest.raises(Error, match="window_"):
        Machine(name="test", distro="nixos", image="x", owner="alice", **values)


def test_text_is_preferred_in_the_clipboard():
    assert desktop.choose_clipboard_type(BytesIO(b"image/png\ntext/plain\n")) == "text/plain"
    assert desktop.choose_clipboard_type(BytesIO(b"image/png\n")) == "image/png"
    with pytest.raises(Error, match="neither"):
        desktop.choose_clipboard_type(BytesIO(b"application/x-kde-cutselection\n"))
