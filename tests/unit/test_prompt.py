from typing import Any

import pytest

from systemd_claude.config import DISTRO_NAMES, Machine
from systemd_claude.prompt import render_prompt


def render(**values) -> str:
    defaults: dict[str, Any] = {"distro": "nixos", "image": "/infra#claude", "owner": "alice"}
    return render_prompt(Machine(name="test", **{**defaults, **values}))


@pytest.mark.parametrize("distro", DISTRO_NAMES)
def test_every_distro_explains_packages(distro):
    assert "package" in render(distro=distro)


def test_limits_come_from_the_configuration():
    text = render(shares=["/srv/share"], allow_domains=["allowed.test"], ports=[8123])
    assert "/srv/share" in text
    assert "allowed.test" in text
    assert "8123" in text
    assert "The internet is reachable" not in text


def test_kvm():
    assert "/dev/kvm is available" in render(kvm=True)
    assert "/dev/kvm is not available" in render()


def test_no_desktop_without_a_gpu():
    assert "systemd-claude desktop test" in render()
    assert "no graphical desktop" in render(render_node="none")


def test_user_text_comes_last():
    assert render(prompt="Answer in German.\n").endswith("\n\nAnswer in German.")
