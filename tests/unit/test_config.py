import tomllib
from typing import Any

import pytest

from systemd_claude.config import NETWORK, SLOTS, UID_BASE_MIN, UID_RANGE, Error, Machine


def machine(**values) -> Machine:
    defaults: dict[str, Any] = {
        "name": "test",
        "distro": "nixos",
        "image": "/flake#claude",
        "owner": "alice",
    }
    return Machine(**{**defaults, **values})


def test_toml_round_trip():
    original = machine(
        shares=["/data/Projects"],
        ports=[27374],
        claude_args=["--model", "opus"],
        prompt='Say "hi" 🐉\nTwice',
    )
    assert Machine(name="test", **tomllib.loads(original.to_toml())) == original


@pytest.mark.parametrize("name", ["", "Test", "1test", "../etc", "a" * 13])
def test_rejects_names(name):
    with pytest.raises(Error):
        machine(name=name)


@pytest.mark.parametrize("share", ["relative", "/with space", "/with:colon", "/line\nbreak"])
def test_rejects_shares(share):
    with pytest.raises(Error):
        machine(shares=[share])


def test_last_slot_stays_inside_the_ranges():
    assert NETWORK.num_addresses == SLOTS * 4
    assert UID_BASE_MIN + SLOTS * UID_RANGE <= 0x6FFF0000


def test_addresses_share_a_subnet():
    target = machine()
    assert target.host_address.ip in target.subnet
    assert target.guest_address.ip in target.subnet
    assert target.host_address != target.guest_address
