"""Background jobs of Claude Code in a machine."""

import json
from pathlib import Path
from typing import Any

from .config import Error


def find_jobs(output: str, directory: Path) -> list[str]:
    """IDs of the jobs in the directory, from the output of claude agents --json --all."""
    try:
        entries = json.loads(output)
    except ValueError:
        entries = None
    if not isinstance(entries, list):
        raise Error("Claude Code did not return a list of its jobs")
    jobs = [entry for entry in entries if _is_job_in(entry, directory)]
    # Only jobs with a process have a PID
    running = [job for job in jobs if "pid" in job]
    return [str(job["id"]) for job in running or jobs]


def _is_job_in(entry: Any, directory: Path) -> bool:
    return (
        isinstance(entry, dict)
        and entry.get("kind") == "background"
        and "id" in entry
        and Path(str(entry.get("cwd", ""))).is_relative_to(directory)
    )
