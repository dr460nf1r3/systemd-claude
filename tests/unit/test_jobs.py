import json
from pathlib import Path

import pytest

from systemd_claude import jobs
from systemd_claude.config import Error

PROJECT = Path("/srv/app")


def find(*entries) -> list[str]:
    return jobs.find_jobs(json.dumps(entries), PROJECT)


def job(name: str, cwd: str = "/srv/app", **values) -> dict:
    return {"id": name, "cwd": cwd, "kind": "background", **values}


def test_only_background_jobs_below_the_directory_are_found():
    assert find(
        job("here"),
        job("worktree", "/srv/app/.claude/worktrees/x"),
        job("elsewhere", "/srv/app2"),
        {"cwd": "/srv/app", "kind": "interactive"},
        "nonsense",
    ) == ["here", "worktree"]


def test_running_jobs_come_before_ended_ones():
    assert find(job("old"), job("new", pid=1)) == ["new"]
    assert find(job("old")) == ["old"]


@pytest.mark.parametrize("output", ["", "error", "{}"])
def test_other_output_is_an_error(output):
    with pytest.raises(Error, match="did not return"):
        jobs.find_jobs(output, PROJECT)
