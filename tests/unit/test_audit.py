import os

import pytest

from factory import make_machine
from systemd_claude import audit


@pytest.fixture
def hooks(tmp_path):
    path = tmp_path / "app/.git/hooks"
    path.mkdir(parents=True)
    (path / "old").write_text("old")
    return path


@pytest.fixture
def report(hooks, tmp_path, capsys):
    """Returns the lines for what has changed since the start of the test."""
    target = make_machine(shares=[str(tmp_path)], audit_files=[".git/hooks", ".envrc"])
    before = audit.read_state(target)

    def get_lines() -> list[str]:
        audit.print_changes(before, audit.read_state(target))
        lines = capsys.readouterr().err.splitlines()[1:]
        return [line.replace(f"{tmp_path}/", "").strip() for line in lines]

    return get_lines


def test_lists_new_changed_and_deleted_files(report, hooks, tmp_path):
    (hooks / "nested").mkdir()
    (hooks / "nested/new").touch()
    (hooks / "old").unlink()
    (tmp_path / ".envrc").touch()
    (tmp_path / "other").touch()
    assert report() == [
        "new      .envrc",
        "new      app/.git/hooks/nested/new",
        "deleted  app/.git/hooks/old",
    ]


@pytest.mark.parametrize(
    "change",
    [
        lambda path: path.write_text("new"),
        lambda path: path.chmod(0o755),
        lambda path: (path.unlink(), path.symlink_to("/bin/sh")),
        lambda path: (path.unlink(), os.mkfifo(path)),
    ],
)
def test_notices_every_kind_of_change(report, hooks, change):
    change(hooks / "old")
    assert report() == ["changed  app/.git/hooks/old"]


def test_same_content_is_no_change(report, hooks):
    (hooks / "old").unlink()
    (hooks / "old").write_text("old")
    assert report() == []


def test_a_replaced_directory_is_listed(report, hooks):
    hooks.rename(hooks.with_name("moved"))
    hooks.symlink_to("moved")
    assert report() == ["new      app/.git/hooks", "deleted  app/.git/hooks/old"]


def test_names_cannot_control_the_terminal(report, hooks):
    (hooks / "a\x1b[2Jb\n").touch()
    assert report() == ["new      app/.git/hooks/a?[2Jb?"]
