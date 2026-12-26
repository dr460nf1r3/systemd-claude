import pytest

from factory import make_machine
from systemd_claude import network
from systemd_claude.config import PRIVATE_NETWORKS, Error, Machine


@pytest.fixture
def resolv_conf(monkeypatch, tmp_path):
    path = tmp_path / "resolv.conf"
    path.write_text("nameserver 127.0.0.53\nsearch example.ts.net lan\n")
    monkeypatch.setattr(network, "RESOLV_CONF", path)
    monkeypatch.setattr(network.shutil, "which", lambda name: f"/bin/{name}")
    return path


def filter_lines(machine: Machine) -> list[str]:
    return [" ".join(rule) for rule in network._build_filter(machine)]


def test_new_connections_to_the_host_are_dropped_last():
    chains = [rule for _, chain, rule in network._build_jumps(make_machine()) if chain == "INPUT"]
    assert chains[-1][-1] == "DROP"
    assert all(rule[-1] == "ACCEPT" for rule in chains[:-1])


def test_default_filter_blocks_private_networks_only():
    lines = filter_lines(make_machine())
    assert all(f"-d {private} -j REJECT" in lines for private in PRIVATE_NETWORKS)
    assert lines[-1] == "-j ACCEPT"


def test_allowed_networks_match_before_blocked_ones():
    lines = filter_lines(make_machine(allow_networks=["192.168.1.5"]))
    assert lines.index("-d 192.168.1.5 -j ACCEPT") < lines.index("-d 192.168.0.0/16 -j REJECT")


def test_allowlist_rejects_everything_else():
    lines = filter_lines(make_machine(allow_domains=["example.org"]))
    assert "--match-set systemd-claude-test dst -j ACCEPT" in lines[-2]
    assert lines[-1] == "-j REJECT"
    assert lines.index("-d 10.0.0.0/8 -j REJECT") < len(lines) - 2


def test_name_server_forwards_only_allowed_domains(resolv_conf):
    unit = network.render_dns_unit(
        make_machine(allow_domains=["a.org", "b.org"], block_domains=["x.a.org"])
    )
    assert "--no-resolv" in unit
    assert "--server=/a.org/b.org/127.0.0.53" in unit
    assert "--ipset=/a.org/b.org/systemd-claude-test" in unit
    assert "--address=/x.a.org/" in unit


def test_name_server_follows_the_host_without_an_allowlist(resolv_conf):
    unit = network.render_dns_unit(make_machine())
    assert "--no-resolv" not in unit
    assert "--ipset" not in unit


@pytest.mark.parametrize("domain", ["*.example.org", "a/b", "a b", "", "Example.org", "a%n"])
def test_domains_are_plain_names(domain):
    with pytest.raises(Error, match="plain name"):
        make_machine(allow_domains=[domain])


def test_networks_are_checked():
    with pytest.raises(Error, match="network"):
        make_machine(allow_networks=["192.168.1.5/24"])


def test_allowlist_set_exists_before_its_rule(commands, monkeypatch, tmp_path):
    monkeypatch.setattr(network, "Path", lambda _path: tmp_path / "sysctl")
    commands.failing += ["-D", "-F", "-X"]
    network.configure_network(make_machine(allow_domains=["example.org"]))
    lines = commands.lines()
    created = lines.index("ipset create systemd-claude-test hash:ip")
    assert created < next(i for i, line in enumerate(lines) if "--match-set" in line)
    assert lines[-1] == "systemctl restart systemd-claude-test-dns.service"


def test_interface_comes_up_after_the_rules(commands, monkeypatch, tmp_path):
    monkeypatch.setattr(network, "Path", lambda _path: tmp_path / "sysctl")
    commands.failing += ["-D", "-F", "-X"]
    network.configure_network(make_machine())
    lines = commands.lines()
    last_rule = max(i for i, line in enumerate(lines) if line.startswith("iptables"))
    assert lines.index("ip link set ve-test up") > last_rule


def test_remove_rules_deletes_until_iptables_fails(commands):
    commands.failing.append("iptables")
    network.remove_rules(make_machine())
    deletions = [call for call in commands.calls if "-D" in call]
    assert len(deletions) == len(network._build_jumps(make_machine()))


def test_guest_uses_the_name_server_on_the_host(resolv_conf):
    target = make_machine()
    text = network.render_guest_network(target)
    assert f"Address={target.guest_address}\n" in text
    assert f"DNS={target.host_address.ip}\n" in text
    assert "Domains=example.ts.net lan\n" in text


JOURNAL = """\
2026-12-25T13:00:00+01:00 host dnsmasq[12]: 1 10.91.0.2/39388 query[A] other.example from 10.91.0.2
2026-12-25T13:00:00+01:00 host dnsmasq[12]: 1 10.91.0.2/39388 config error is REFUSED (EDE: not ready)
2026-12-25T13:00:01+01:00 host dnsmasq[12]: 2 10.91.0.2/39389 query[AAAA] other.example from 10.91.0.2
2026-12-25T13:00:01+01:00 host dnsmasq[12]: 2 10.91.0.2/39389 config error is REFUSED (EDE: not ready)
2026-12-25T13:00:02+01:00 host dnsmasq[12]: 3 10.91.0.2/59372 query[A] bad.test from 10.91.0.2
2026-12-25T13:00:02+01:00 host dnsmasq[12]: 3 10.91.0.2/59372 config bad.test is NXDOMAIN
2026-12-25T13:00:03+01:00 host dnsmasq[12]: 4 10.91.0.2/46201 query[A] ok.test from 10.91.0.2
2026-12-25T13:00:03+01:00 host dnsmasq[12]: 4 10.91.0.2/46201 forwarded ok.test to 127.0.0.53
"""  # noqa: E501


def test_blocked_domains_are_counted():
    assert network.find_blocked_domains(JOURNAL) == {
        "other.example": (2, "2026-12-25T13:00:01+01:00"),
        "bad.test": (1, "2026-12-25T13:00:02+01:00"),
    }


def test_queries_are_only_logged_with_a_filter(resolv_conf):
    assert "--log-queries" not in network.render_dns_unit(make_machine())
    assert "--log-queries" in network.render_dns_unit(make_machine(block_domains=["bad.test"]))
