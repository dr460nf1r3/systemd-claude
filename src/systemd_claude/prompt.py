"""Text that tells Claude Code what it can do in the machine."""

from .config import Machine
from .distros import get_distro


def render_prompt(machine: Machine) -> str:
    facts = [
        f"You run in the systemd-nspawn machine {machine.name!r}, not on the user's host.",
        "sudo works without a password. You may install packages and change the system.",
        get_distro(machine).prompt,
        *_describe_lifetime(machine),
        _describe_shares(machine),
        *_describe_protection(machine),
        *_describe_claude_config(machine),
        _describe_desktop(machine),
        "Docker works in the machine if it is installed.",
        _describe_kvm(machine),
        *_describe_network(machine),
    ]
    text = "# Environment of this machine\n\n" + "\n".join(f"- {fact}" for fact in facts)
    return f"{text}\n\n{machine.prompt.strip()}" if machine.prompt.strip() else text


def _describe_lifetime(machine: Machine) -> list[str]:
    if not machine.ephemeral:
        return []
    return ["This machine is temporary. Everything outside of the shares is lost when it stops."]


def _describe_shares(machine: Machine) -> str:
    if not machine.all_shares:
        return "No directory is shared with the host."
    text = "Shared with the host at the same paths. "
    if machine.shares:
        text += f"Writable: {', '.join(machine.shares)}. "
    if machine.read_only_shares:
        text += f"Read-only: {', '.join(machine.read_only_shares)}. "
    return (
        f"{text}Everything else exists only in the machine. Files in the shares that belong to "
        "other users of the host are read-only, also with sudo."
    )


def _describe_protection(machine: Machine) -> list[str]:
    facts = []
    if machine.hidden_files:
        facts.append(
            f"The user hides these files in the shares: {', '.join(machine.hidden_files)}."
        )
    if machine.read_only_files:
        names = ", ".join(machine.read_only_files)
        facts.append(f"These files in the shares are read-only: {names}.")
    return facts


def _describe_claude_config(machine: Machine) -> list[str]:
    facts = []
    if machine.claude_config:
        names = ", ".join(machine.claude_config)
        facts.append(f"From the host and read-only in ~/.claude: {names}.")
    if machine.claude_shares:
        names = ", ".join(machine.claude_shares)
        facts.append(f"Shared with the host and writable in ~/.claude: {names}.")
    return facts


def _describe_desktop(machine: Machine) -> str:
    if machine.render_node == "none":
        return "There is no graphical desktop, because the machine has no GPU."
    return (
        "The kwin MCP server controls a KDE Plasma desktop. Use it to start and test graphical "
        "applications. The desktop runs in the background, unless the user opens it in a window "
        f"with: systemd-claude desktop {machine.name}"
    )


def _describe_kvm(machine: Machine) -> str:
    if machine.kvm:
        return "/dev/kvm is available for QEMU and NixOS tests."
    return "/dev/kvm is not available, so virtual machines are slow or do not start."


def _describe_network(machine: Machine) -> list[str]:
    facts = []
    if machine.allow_domains:
        facts.append(
            "The network is limited to these domains and their subdomains: "
            f"{', '.join(machine.allow_domains)}."
        )
    else:
        facts.append("The internet is reachable.")
    if machine.block_domains:
        facts.append(f"These domains do not resolve: {', '.join(machine.block_domains)}.")
    if machine.block_networks:
        facts.append(f"These networks are blocked: {', '.join(machine.block_networks)}.")
    if machine.allow_networks:
        facts.append(f"These networks are always reachable: {', '.join(machine.allow_networks)}.")
    if machine.ports:
        ports = ", ".join(str(port) for port in machine.ports)
        facts.append(f"These ports of 127.0.0.1 lead to services on the host: {ports}.")
    if machine.port_rules:
        facts.append(
            "On these ports, only the listed HTTP requests and MCP tools are allowed: "
            f"{', '.join(machine.port_rules)}."
        )
    facts.append(
        "The user sets these limits on the host. If one of them blocks the task, say so "
        "instead of working around it."
    )
    return facts
