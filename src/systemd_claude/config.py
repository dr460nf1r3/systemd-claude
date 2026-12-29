import json
import pwd
import re
import tomllib
import zlib
from dataclasses import asdict, dataclass, field
from ipaddress import IPv4Interface, IPv4Network
from pathlib import Path
from typing import NamedTuple

DECLARED_DIR = Path("/etc/systemd-claude")
CREATED_DIR = Path("/var/lib/systemd-claude")
MACHINES_DIR = Path("/var/lib/machines")
RUNTIME_DIR = Path("/run/systemd-claude")

GUEST_ID = 1000
# systemd's container UID range starts here, see https://systemd.io/UIDS-GIDS
UID_BASE_MIN = 0x80000
UID_RANGE = 0x10000
SLOTS = 4096
NETWORK = IPv4Network("10.91.0.0/18")
DISTRO_NAMES = ("garuda", "nixos")

# "ve-" plus the name must fit into the 15 characters of an interface name
NAME_PATTERN = re.compile(r"[a-z][a-z0-9-]{0,11}")
# No leading dot, so .credentials.json cannot be shared
CLAUDE_CONFIG_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
PACKAGE_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._+-]*")
MIN_SCALE, MAX_SCALE = 0.5, 4
WINDOW_SIZE_PATTERN = re.compile(r"[1-9][0-9]{2,4}x[1-9][0-9]{2,4}")
MEMORY_PATTERN = re.compile(r"[1-9][0-9]*[KMGT%]")
PORT_RULE_PATTERN = re.compile(r"(\d{1,5}) ([A-Z]+|\*) (/[!-~]*)((?: [!-~]+)*)")
DOMAIN_PATTERN = re.compile(r"[a-z0-9_]([a-z0-9_.-]*[a-z0-9])?")

# RFC 1918, carrier-grade NAT (also Tailscale) and link-local addresses
PRIVATE_NETWORKS = (
    "10.0.0.0/8",
    "100.64.0.0/10",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.168.0.0/16",
)


class Error(Exception):
    pass


class PortRule(NamedTuple):
    port: int
    method: str
    path: str
    # MCP tools, if the requests are limited to them
    tools: tuple[str, ...]


def parse_port_rule(text: str) -> PortRule:
    match = PORT_RULE_PATTERN.fullmatch(text)
    if match is None:
        raise Error(f"port rule {text!r} must look like '8080 GET /path'")
    port, method, path, tools = match.groups()
    rule = PortRule(int(port), method, path, tuple(tools.split()))
    if rule.tools and rule.method != "POST":
        raise Error(f"port rule {text!r}: only POST can be limited to MCP tools")
    return rule


@dataclass(frozen=True)
class Machine:
    name: str
    distro: str
    image: str
    owner: str
    guest_user: str = "claude"
    shares: list[str] = field(default_factory=list)
    read_only_shares: list[str] = field(default_factory=list)
    hidden_files: list[str] = field(default_factory=list)
    read_only_files: list[str] = field(default_factory=list)
    audit_files: list[str] = field(default_factory=list)
    share_gids: list[int] = field(default_factory=list)
    ports: list[int] = field(default_factory=list)
    port_rules: list[str] = field(default_factory=list)
    allow_domains: list[str] = field(default_factory=list)
    block_domains: list[str] = field(default_factory=list)
    allow_networks: list[str] = field(default_factory=list)
    block_networks: list[str] = field(default_factory=lambda: list(PRIVATE_NETWORKS))
    render_node: str = "auto"
    window_size: str = "1600x900"
    window_scale: float = 1.0
    kvm: bool = False
    ephemeral: bool = False
    project_only: bool = False
    memory: str = ""
    cpus: int = 0
    tasks: int = 0
    notifications: bool = True
    claude_args: list[str] = field(default_factory=list)
    claude_config: list[str] = field(default_factory=list)
    claude_shares: list[str] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    setup: str = ""
    prompt: str = ""

    def __post_init__(self) -> None:
        if not NAME_PATTERN.fullmatch(self.name):
            raise Error(f"machine name {self.name!r} must match {NAME_PATTERN.pattern}")
        if self.distro not in DISTRO_NAMES:
            raise Error(f"distro must be {' or '.join(DISTRO_NAMES)}, not {self.distro!r}")
        self._check_shares()
        self._check_limits()
        for package in self.packages:
            if not PACKAGE_PATTERN.fullmatch(package):
                raise Error(f"package {package!r} must be the name of a package")
        self._check_window()
        self._check_network()

    def _check_shares(self) -> None:
        if both := set(self.shares) & set(self.read_only_shares):
            raise Error(f"{', '.join(sorted(both))}: in shares and read_only_shares")
        for share in self.all_shares:
            if not share.startswith("/") or re.search(r"[\s:\\%]", share):
                raise Error(f"share {share!r} must be an absolute path without spaces, : \\ or %")
        for pattern in (*self.hidden_files, *self.read_only_files, *self.audit_files):
            if not pattern or pattern.startswith("/") or ".." in Path(pattern).parts:
                raise Error(f"{pattern!r} must be a path relative to any directory in the shares")
        for key, entries in (
            ("claude_config", self.claude_config),
            ("claude_shares", self.claude_shares),
        ):
            for entry in entries:
                if not CLAUDE_CONFIG_PATTERN.fullmatch(entry):
                    raise Error(f"{key} {entry!r} must be the name of an entry in ~/.claude")
        if both := set(self.claude_config) & set(self.claude_shares):
            raise Error(f"{', '.join(sorted(both))}: in claude_config and claude_shares")

    def _check_limits(self) -> None:
        if self.memory and not MEMORY_PATTERN.fullmatch(self.memory):
            raise Error(f"memory {self.memory!r} must be a size such as 16G or 50%")
        if self.cpus < 0 or self.tasks < 0:
            raise Error("cpus and tasks must not be negative")

    def _check_window(self) -> None:
        if not WINDOW_SIZE_PATTERN.fullmatch(self.window_size):
            raise Error(f"window_size {self.window_size!r} must look like 1600x900")
        if not MIN_SCALE <= self.window_scale <= MAX_SCALE:
            raise Error(f"window_scale must be between {MIN_SCALE} and {MAX_SCALE}")

    def _check_network(self) -> None:
        for rule in self.port_rules:
            if parse_port_rule(rule).port not in self.ports:
                raise Error(f"port rule {rule!r}: the port is not in ports")
        for domain in (*self.allow_domains, *self.block_domains):
            if not DOMAIN_PATTERN.fullmatch(domain):
                raise Error(f"domain {domain!r} must be a plain name, it includes its subdomains")
        for network in (*self.allow_networks, *self.block_networks):
            try:
                IPv4Network(network)
            except ValueError as error:
                raise Error(f"network {network!r}: {error}") from error

    @property
    def all_shares(self) -> list[str]:
        return [*self.shares, *self.read_only_shares]

    @property
    def slot(self) -> int:
        return zlib.crc32(self.name.encode()) % SLOTS

    @property
    def uid_base(self) -> int:
        return UID_BASE_MIN + self.slot * UID_RANGE

    @property
    def interface(self) -> str:
        return f"ve-{self.name}"

    @property
    def subnet(self) -> IPv4Network:
        return IPv4Network((int(NETWORK.network_address) + self.slot * 4, 30))

    @property
    def host_address(self) -> IPv4Interface:
        return IPv4Interface((self.subnet[1], 30))

    @property
    def guest_address(self) -> IPv4Interface:
        return IPv4Interface((self.subnet[2], 30))

    @property
    def root(self) -> Path:
        return MACHINES_DIR / self.name

    @property
    def runtime(self) -> Path:
        return RUNTIME_DIR / self.name

    @property
    def exchange(self) -> Path:
        """Host side of /run/systemd-claude in the machine."""
        return self.runtime / "exchange"

    @property
    def applied_config(self) -> Path:
        """The configuration that the machine was started with."""
        return self.runtime / "applied.toml"

    @property
    def desktop_environment(self) -> Path:
        """Read by the units of the desktop in the machine."""
        return self.exchange / "desktop.env"

    @property
    def session(self) -> str:
        """The session of the guest user, as --machine expects it."""
        return f"{self.guest_user}@{self.name}"

    @property
    def unit(self) -> str:
        return f"systemd-nspawn@{self.name}.service"

    @property
    def owner_entry(self) -> pwd.struct_passwd:
        try:
            return pwd.getpwnam(self.owner)
        except KeyError as error:
            raise Error(f"no user {self.owner!r} on this host") from error

    def to_toml(self) -> str:
        values = asdict(self)
        # The name of the file
        del values["name"]
        # JSON strings, integers, booleans and arrays of them are valid TOML, but not the
        # surrogate pairs that JSON escapes emoji with
        return "".join(
            f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in values.items()
        )


def find_config(name: str) -> Path | None:
    for directory in (DECLARED_DIR, CREATED_DIR):
        path = directory / f"{name}.toml"
        if path.exists():
            return path
    return None


def load_machine(name: str) -> Machine:
    path = find_config(name)
    if path is None:
        raise Error(f"no machine {name!r}, see: systemd-claude create --help")
    try:
        return Machine(name=name, **tomllib.loads(path.read_text()))
    except (TypeError, tomllib.TOMLDecodeError) as error:
        raise Error(f"{path}: {error}") from error


def load_machines() -> list[Machine]:
    names = {
        path.stem for directory in (DECLARED_DIR, CREATED_DIR) for path in directory.glob("*.toml")
    }
    return [load_machine(name) for name in sorted(names)]


def require_unique_slot(machine: Machine) -> None:
    for other in load_machines():
        if other.name != machine.name and other.slot == machine.slot:
            raise Error(f"{machine.name} gets the UID range of {other.name}, use another name")
