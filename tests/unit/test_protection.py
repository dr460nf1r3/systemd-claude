import pytest

from systemd_claude import protection
from systemd_claude.config import Error, Machine


def make_machine(share, **values) -> Machine:
    return Machine(
        name="test", distro="nixos", image="x", owner="alice", shares=[str(share)], **values
    )


@pytest.fixture
def share(tmp_path):
    for name in ("app/.env", "app/.env.local", "app/.git/hooks/pre-commit", "app/hooks/x"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    (tmp_path / "link").mkdir()
    (tmp_path / "link/.env").symlink_to("/etc/passwd")
    return tmp_path


def test_patterns_match_the_end_of_a_path(share):
    target = make_machine(share, hidden_files=[".env*"], read_only_files=[".git/hooks"])
    lines = protection.render_protection(target)
    assert sorted(lines) == [
        f"BindReadOnly={target.runtime}/shares/0/app/.git/hooks:{share}/app/.git/hooks",
        f"Inaccessible={share}/app/.env",
        f"Inaccessible={share}/app/.env.local",
    ]


def test_nothing_is_searched_by_default(share, monkeypatch):
    monkeypatch.setattr(protection.os, "walk", None)
    assert protection.render_protection(make_machine(share)) == []


def test_names_that_systemd_would_split_are_refused(share):
    (share / "a:b").touch()
    with pytest.raises(Error, match="cannot be protected"):
        protection.render_protection(make_machine(share, hidden_files=["a*"]))


@pytest.mark.parametrize("pattern", ["", "/etc/passwd", "../.env"])
def test_rejects_patterns(share, pattern):
    with pytest.raises(Error, match="relative"):
        make_machine(share, hidden_files=[pattern])
