import re
import shutil
from pathlib import Path

from .config import Error, Machine
from .run import is_successful, run

# Log lines of dnsmasq with --log-queries=extra, which numbers the queries
QUERY_PATTERN = re.compile(r": (?P<number>\d+) \S+ query\[\w+\] (?P<domain>\S+) from ")
REFUSAL_PATTERN = re.compile(r": (?P<number>\d+) \S+ config \S+ is (REFUSED|NXDOMAIN)")
RESOLV_CONF = Path("/etc/resolv.conf")

Rule = tuple[str, ...]


def get_dns_unit(machine: Machine) -> str:
    return f"systemd-claude-{machine.name}-dns.service"


def _get_filter_name(machine: Machine) -> str:
    return f"systemd-claude-{machine.name}"


def _build_filter(machine: Machine) -> list[Rule]:
    """Rules for the connections that the machine opens, the first match decides."""
    reject = ("-j", "REJECT")
    rules: list[Rule] = [
        ("-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT"),
        ("!", "-s", str(machine.subnet), "-j", "DROP"),
    ]
    rules += [("-d", network, "-j", "ACCEPT") for network in machine.allow_networks]
    rules += [("-d", network, *reject) for network in machine.block_networks]
    # Other name servers would bypass the domain lists
    rules += [("-p", proto, "--dport", "53", *reject) for proto in ("udp", "tcp")]
    rules.append(("-p", "tcp", "--dport", "853", *reject))
    if machine.allow_domains:
        rules.append(("-m", "set", "--match-set", _get_filter_name(machine), "dst", "-j", "ACCEPT"))
        rules.append(reject)
    else:
        rules.append(("-j", "ACCEPT"))
    return rules


def _build_jumps(machine: Machine) -> list[tuple[str, str, Rule]]:
    """Rules in shared chains, in the order in which they have to match."""
    interface = machine.interface
    replies = ("-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT")
    dns = ("-i", interface, "-d", str(machine.host_address.ip), "--dport", "53", "-j", "ACCEPT")
    return [
        (
            "nat",
            "POSTROUTING",
            ("-s", str(machine.subnet), "!", "-o", interface, "-j", "MASQUERADE"),
        ),
        # Accepted explicitly because Docker sets the FORWARD policy to DROP
        ("filter", "FORWARD", ("-i", interface, "-j", _get_filter_name(machine))),
        ("filter", "FORWARD", ("-o", interface, *replies)),
        ("filter", "INPUT", ("-i", interface, *replies)),
        ("filter", "INPUT", ("-p", "udp", *dns)),
        ("filter", "INPUT", ("-p", "tcp", *dns)),
        ("filter", "INPUT", ("-i", interface, "-j", "DROP")),
    ]


def configure_network(machine: Machine) -> None:
    interface = machine.interface
    if shutil.which("nmcli"):
        run("nmcli", "device", "set", interface, "managed", "no", check=False, capture_output=True)
    Path(f"/proc/sys/net/ipv6/conf/{interface}/disable_ipv6").write_text("1")
    Path("/proc/sys/net/ipv4/ip_forward").write_text("1")

    remove_rules(machine)
    if machine.allow_domains:
        run("ipset", "create", _get_filter_name(machine), "hash:ip")
    run("iptables", "-w", "-N", _get_filter_name(machine))
    for rule in _build_filter(machine):
        run("iptables", "-w", "-A", _get_filter_name(machine), *rule)
    for table, chain, rule in reversed(_build_jumps(machine)):
        run("iptables", "-w", "-t", table, "-I", chain, *rule)

    # Not before the rules, or the first connections of the machine are unfiltered
    run("ip", "address", "replace", str(machine.host_address), "dev", interface)
    run("ip", "link", "set", interface, "up")
    run("systemctl", "restart", get_dns_unit(machine))


def remove_rules(machine: Machine) -> None:
    is_successful("systemctl", "stop", get_dns_unit(machine))
    for table, chain, rule in _build_jumps(machine):
        while is_successful("iptables", "-w", "-t", table, "-D", chain, *rule):
            pass
    is_successful("iptables", "-w", "-F", _get_filter_name(machine))
    is_successful("iptables", "-w", "-X", _get_filter_name(machine))
    is_successful("ipset", "destroy", _get_filter_name(machine))


def _read_resolv_conf(key: str) -> list[str]:
    if not RESOLV_CONF.exists():
        return []
    lines = [line.split() for line in RESOLV_CONF.read_text().splitlines()]
    return [value for words in lines if words[:1] == [key] for value in words[1:]]


def render_dns_unit(machine: Machine) -> str:
    dnsmasq = shutil.which("dnsmasq")
    if dnsmasq is None:
        raise Error("dnsmasq is not installed")
    options = [
        "--keep-in-foreground",
        "--conf-file=/dev/null",
        "--pid-file=",
        "--no-hosts",
        "--bind-interfaces",
        f"--listen-address={machine.host_address.ip}",
    ]
    if machine.block_domains or machine.allow_domains:
        options += ["--log-queries=extra", "--log-facility=-"]
    if machine.block_domains:
        options.append(f"--address=/{'/'.join(machine.block_domains)}/")
    if machine.allow_domains:
        domains = "/".join(machine.allow_domains)
        servers = _read_resolv_conf("nameserver") or ["9.9.9.9"]
        # Without a server for all other names, dnsmasq refuses them
        options.append("--no-resolv")
        options += [f"--server=/{domains}/{server}" for server in servers]
        options.append(f"--ipset=/{domains}/{_get_filter_name(machine)}")
    lines = " \\\n  ".join([dnsmasq, *options])
    return f"[Unit]\nDescription=Name server of {machine.name}\n\n[Service]\nExecStart={lines}\n"


def find_blocked_domains(journal: str) -> dict[str, tuple[int, str]]:
    """Number and time of the last refused query for each domain."""
    queries: dict[str, str] = {}
    blocked: dict[str, tuple[int, str]] = {}
    for line in journal.splitlines():
        if match := QUERY_PATTERN.search(line):
            queries[match["number"]] = match["domain"]
        elif (match := REFUSAL_PATTERN.search(line)) and match["number"] in queries:
            domain = queries.pop(match["number"])
            count, _ = blocked.get(domain, (0, ""))
            blocked[domain] = (count + 1, line.split()[0])
    return blocked


def render_guest_network(machine: Machine) -> str:
    return (
        "[Match]\nKind=veth\nName=host0\n\n"
        f"[Network]\nAddress={machine.guest_address}\nGateway={machine.host_address.ip}\n"
        f"DNS={machine.host_address.ip}\nDomains={' '.join(_read_resolv_conf('search'))}\n"
        "LinkLocalAddressing=no\nIPv6AcceptRA=no\n"
    )
