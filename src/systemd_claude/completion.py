"""Candidates for the shell completion, read from the argument parser."""

import argparse
from importlib import resources

from . import config

SHELLS = ("bash", "fish", "zsh")


def print_script(args: argparse.Namespace) -> None:
    script = resources.files("systemd_claude") / "data" / f"completion.{args.shell}"
    print(script.read_text(), end="")


def print_candidates(parser: argparse.ArgumentParser, words: list[str]) -> None:
    for candidate, description in find_candidates(parser, words).items():
        print(f"{candidate}\t{description}" if description else candidate)


def find_candidates(parser: argparse.ArgumentParser, words: list[str]) -> dict[str, str]:
    """Return what can stand in place of the last word, with descriptions."""
    *typed, current = words
    commands = find_commands(parser)
    if not typed:
        return {name: sub.description for name, sub in commands.items() if sub.description}
    if typed[0] not in commands:
        return {}
    actions = commands[typed[0]]._actions  # noqa: SLF001
    expected = find_expected(actions, typed[1:])
    if expected and expected.nargs == argparse.REMAINDER:
        return {"--ephemeral": "run in a temporary copy"} if typed[0] == "run" else {}
    if current.startswith("-") and not (expected and expected.option_strings):
        in_rest = expected is None and any(action.nargs == argparse.REMAINDER for action in actions)
        return {} if in_rest else describe_options(actions)
    return describe_values(expected) if expected else {}


def find_expected(actions: list[argparse.Action], typed: list[str]) -> argparse.Action | None:
    """Return the option or positional argument that the next word belongs to."""
    options = {flag: action for action in actions for flag in action.option_strings}
    positionals = [action for action in actions if not action.option_strings]
    value_of: argparse.Action | None = None
    for word in typed:
        if value_of:
            value_of = None
        elif positionals and positionals[0].nargs == argparse.REMAINDER:
            return None
        elif word in options:
            value_of = options[word] if options[word].nargs != 0 else None
        elif not word.startswith("-"):
            positionals = positionals[1:]
    return value_of or next(iter(positionals), None)


def describe_options(actions: list[argparse.Action]) -> dict[str, str]:
    return {
        action.option_strings[-1]: (action.help or "").replace("%%", "%")
        for action in actions
        if action.option_strings
    }


def find_commands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:  # noqa: SLF001
        if isinstance(action, argparse._SubParsersAction):  # noqa: SLF001
            return dict(action.choices)
    return {}


def describe_values(action: argparse.Action) -> dict[str, str]:
    if action.dest == "name":
        return {machine.name: machine.distro for machine in config.load_machines()}
    return {str(choice): "" for choice in action.choices or ()}
