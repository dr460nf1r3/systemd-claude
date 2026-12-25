# Network filter

By default, a machine reaches the internet, but no private networks. The local network and [Tailscale](https://tailscale.com) are among them. The ranges are listed in `block_networks`.

Services on the host are not reachable either. To forward a TCP port of the host's `127.0.0.1` to the same port in the machine, add it to `ports`.

## Reaching a single host

Add the address to `allow_networks`. It has precedence over `block_networks`:

```toml
allow_networks = ["192.168.1.20/32"]
```

## Blocklist

The domains in `block_domains` and their subdomains do not resolve in the machine:

```toml
block_domains = ["example.com"]
```

The blocklist only applies to names. A program that brings its own name resolution, such as DNS over HTTPS, can bypass it. Use the allowlist if this matters.

## Allowlist

If `allow_domains` is set, the machine only reaches these domains, their subdomains and `allow_networks`:

```toml
allow_domains = ["anthropic.com", "claude.ai", "claude.com", "github.com"]
```

Keep in mind that package managers and Git hosts often use further domains for downloads. If a download fails, see [Finding blocked domains](#finding-blocked-domains).

> [!NOTE]
> The filter works on addresses. If an allowed domain shares its address with other sites, for example on a CDN, these are reachable as well.

## How the filter works

Every machine has its own _dnsmasq_ instance on the host, which is the only name server it can use. Connections to other name servers are rejected on the ports 53 and 853. With an allowlist, _dnsmasq_ adds the addresses of the allowed domains to an _ipset_ when they are resolved, and _iptables_ rejects connections to all other addresses.

IPv6 is disabled between the host and the machine, so the filter only has to handle IPv4.

## Finding blocked domains

If a program fails because of the filter, list the domains that were refused since the last boot of the host:

```console
$ systemd-claude blocked claude
```

The first column is the number of queries, followed by the time of the last one. Add the domains that the machine needs to `allow_domains`. Connections to an address without a domain are not listed.

If `allow_domains` or `block_domains` is set, the name server writes all queries of the machine to the journal of the host.
