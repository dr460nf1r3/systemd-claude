import shlex
import subprocess
from pathlib import Path
from typing import Any

from .config import Error


def run(
    *command: str | Path, check: bool = True, **options: Any
) -> subprocess.CompletedProcess[str]:
    argv = [str(part) for part in command]
    try:
        result = subprocess.run(argv, text=True, check=False, **options)
    except FileNotFoundError as error:
        raise Error(f"{argv[0]} is not installed") from error
    if check and result.returncode != 0:
        detail = f": {result.stderr.strip()}" if result.stderr else ""
        raise Error(f"{shlex.join(argv)} failed with status {result.returncode}{detail}")
    return result


def capture_output(*command: str | Path) -> str:
    return run(*command, stdout=subprocess.PIPE).stdout.strip()


def is_successful(*command: str | Path) -> bool:
    return run(*command, check=False, capture_output=True).returncode == 0
