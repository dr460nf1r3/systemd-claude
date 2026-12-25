# systemd-claude

[![Check](https://github.com/dr460nf1r3/systemd-claude/actions/workflows/check.yml/badge.svg)](https://github.com/dr460nf1r3/systemd-claude/actions/workflows/check.yml)
[![Built with Nix](https://img.shields.io/static/v1?logo=nixos&logoColor=white&label=&message=Built%20with%20Nix&color=41439a)](https://builtwithnix.org)
[![License: GPL v3+](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-3776ab?logo=python&logoColor=white)](https://www.python.org)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Commitizen friendly](https://img.shields.io/badge/commitizen-friendly-brightgreen.svg)](https://commitizen-tools.github.io/commitizen/)
[![Renovate enabled](https://img.shields.io/badge/renovate-enabled-brightgreen?logo=renovate&logoColor=white)](https://docs.renovatebot.com)

systemd-claude runs [Claude Code](https://code.claude.com/docs) in [systemd-nspawn](https://www.freedesktop.org/software/systemd/man/latest/systemd-nspawn.html) machines with a KDE Plasma desktop. The desktop opens as a window on the host. Claude Code drives the same desktop from inside the machine with [kwin-mcp](https://github.com/isac322/kwin-mcp), so you can watch and use an application while it is being tested.

A machine is a container with its own user namespace. Claude Code can use _sudo_ in it without a password, but root in the machine is an unprivileged UID on the host.

## Installation

The host needs the following:

- systemd, _sudo_, _dnsmasq_, _iptables_, _ipset_, _iproute2_, Python 3.11 or later and util-linux 2.39 or later
- shares on a file system that supports ID-mapped mounts, such as Btrfs, ext4 or XFS
- for the desktop, a Wayland compositor with the [security-context](https://wayland.app/protocols/security-context-v1) protocol, such as KWin
- for NixOS machines, Nix with flakes

### NixOS

Add this flake as the input `systemd-claude`, import its host module and enable it:

```nix
{
  imports = [ inputs.systemd-claude.nixosModules.host ];

  programs.systemd-claude = {
    enable = true;
    owner = "alice";
    machines.claude.shares = [ "/home/alice/projects" ];
  };
}
```

This declares the machine `claude`, which runs the default NixOS configuration of this flake. It is installed when the machine is started for the first time. If the configuration changes, the new system is installed on the next start.

To adjust the default configuration, add NixOS modules:

```nix
{
  programs.systemd-claude.machines.claude.modules = [
    (
      { pkgs, ... }:
      {
        environment.systemPackages = [ pkgs.nodejs ];
      }
    )
  ];
}
```

To keep the machine small, the default configuration leaves out KDE PIM, speech output, documentation, Qt 5 integration and several KDE applications such as Okular. Each of them can be enabled with its NixOS option. The applications are listed in `environment.plasma6.excludePackages`. Prebuilt binaries run through [nix-ld](https://github.com/nix-community/nix-ld). If one of them fails because of a missing library, add the library to `programs.nix-ld.libraries`.

To replace the default configuration, set `image` to the store path of another system that imports `nixosModules.guest`. Further machines are added as `machines.<name>`. Set `defaultMachine` to `false` if you do not want the machine `claude`.

### Other distributions

Install a checkout of this repository with _uv_. The systemd units of a machine run the program as root, so it has to be in a directory that only root can write to:

```console
# UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin uv tool install --python /usr/bin/python3 <checkout>
```

where `<checkout>` is the directory of the repository.

## Usage

Run `systemd-claude` as your user. It calls _sudo_ where root is needed.

### NixOS machine from the command line

Machines that the NixOS module declares are ready to use. On other hosts with Nix, create a machine from the configuration in this flake and share a directory with it:

```console
$ systemd-claude create claude --image <checkout>#claude-x86_64 --share ~/projects
```

On aarch64, use `claude-aarch64`. To adjust the configuration, extend it in your own flake with `nixosConfigurations.claude-x86_64.extendModules` and pass that one to `--image`. If it sets `systemd-claude.user`, pass the same name to `--guest-user`.

The machine has its own Nix store. After changing the configuration, stop the machine and run `systemd-claude update claude`.

### Garuda Linux machine

Build a root directory with [image-builder](https://gitlab.com/garuda-linux/tools/image-builder):

```console
# ./build.sh nspawn mokka
```

Then create the machine from it:

```console
$ systemd-claude create garuda --image <image_builder>/mkosi.output/garuda-nspawn-mokka --share ~/projects
```

where `<image_builder>` is the checkout of image-builder. This updates the packages and installs `claude-code` and kwin-mcp, so it needs network access. Update the machine from inside with _garuda-update_.

The pacman hooks for the initramfs, the boot loader and Secure Boot are turned off, because a machine boots without them (`/etc/systemd-claude/pacman-hooks`).

### Claude Code

Change to a directory in one of the shares and run:

```console
$ systemd-claude run claude
```

Log in on the first run. The login stays in the machine. Further arguments are passed to _claude_, for example `systemd-claude run claude --continue`.

### Desktop

To open the desktop in a window, run:

```console
$ systemd-claude desktop claude
```

Applications that Claude Code starts appear in this window, and kwin-mcp sends its input to the same session. Accessibility is switched on, so kwin-mcp can also read the controls of the applications.

### Other commands

| Command                                 | Effect                                             |
| --------------------------------------- | -------------------------------------------------- |
| `systemd-claude shell <name> [command]` | runs a shell or a command in the current directory |
| `systemd-claude start <name>`           | starts a machine                                   |
| `systemd-claude stop <name>`            | stops a machine                                    |
| `systemd-claude remove <name>`          | deletes a machine and keeps the shares             |
| `systemd-claude list`                   | lists the machines                                 |

`machinectl` and `journalctl --machine=<name>` work as with any other nspawn machine.

## Configuration

Machines declared in the NixOS module are stored in `/etc/systemd-claude/<name>.toml`, machines created with `--image` in `/var/lib/systemd-claude/<name>.toml`. The keys are the same as the module options. Changes apply when the machine is started the next time.

| Key              | Default          | Content                                                                   |
| ---------------- | ---------------- | ------------------------------------------------------------------------- |
| `distro`         |                  | `nixos` or `garuda`                                                       |
| `image`          |                  | `<flake>#<configuration>`, or a root directory or tar archive             |
| `owner`          |                  | host user the shares are written as                                       |
| `guest_user`     | `"claude"`       | user in the machine                                                       |
| `shares`         | `[]`             | host directories, writable in the machine at the same path                |
| `share_gids`     | `[]`             | further host group IDs whose files in the shares are writable             |
| `ports`          | `[]`             | TCP ports of the host's `127.0.0.1`, forwarded into the machine           |
| `allow_domains`  | `[]`             | if not empty, only these domains are reachable                            |
| `block_domains`  | `[]`             | domains that do not resolve                                               |
| `allow_networks` | `[]`             | IPv4 networks that are always reachable                                   |
| `block_networks` | private networks | IPv4 networks that are not reachable                                      |
| `render_node`    | `"auto"`         | first AMD or Intel GPU, `"none"`, or a path such as `/dev/dri/renderD128` |
| `kvm`            | `false`          | access to `/dev/kvm` of the host, for example for QEMU and NixOS tests    |
| `claude_args`    | `[]`             | arguments that `systemd-claude run` always passes to _claude_             |

### Network filter

By default, a machine reaches the internet, but no private networks (`block_networks`). This includes the local network and Tailscale. To reach a single host in them, add its address to `allow_networks`.

`block_domains` is a blocklist. The domains in it and their subdomains do not resolve in the machine.

`allow_domains` is an allowlist. If it is set, the machine only reaches these domains, their subdomains and `allow_networks`:

```toml
allow_domains = ["anthropic.com", "claude.ai", "claude.com", "github.com"]
```

A _dnsmasq_ instance on the host is the only name server the machine can use. With an allowlist, it adds the addresses of the allowed domains to an _ipset_, and the firewall rejects connections to all other addresses.

> [!NOTE]
>
> - The filter works on addresses. If an allowed domain shares its address with other sites, for example on a CDN, these are reachable as well.
> - The blocklist only applies to names. A program that brings its own name resolution, such as DNS over HTTPS, can bypass it. Use the allowlist if this matters.

## Isolation

> [!WARNING]
> Shares are writable. Claude Code can change Git hooks, build scripts and `.envrc` files in them, and these run with your permissions when you use them on the host.

- Files in the shares that belong to other users are not writable.
- Services on the host are blocked, except for `ports`. See [Network filter](#network-filter) for other networks.
- The compositor sees the machine as a sandboxed Wayland client and can refuse privileged protocols to it.
- The GPU render node is shared with the host, which exposes the kernel driver to the machine. Set `render_node` to `none` to prevent this. The desktop does not work then, because KWin needs a render node.
- With `kvm`, the machine can start virtual machines, which exposes the KVM code of the host kernel to it.

## Troubleshooting

### Permission denied in a share

The kernel refuses writes to a file if its group is not mapped into the machine. Only the primary group of `owner` and the group with the UID of `owner` are mapped by default. `stat --format=%g <file>` prints the group ID of the file. Add it to `share_gids` and restart the machine.

### No network in the machine

The _iptables_ rules are added when the machine starts. If the firewall of the host was reloaded since then, stop and start the machine.

If only some addresses fail, check the [network filter](#network-filter).

### create asks for another name

The UID range and the subnet are derived from the name of the machine. If two names result in the same range, one of them has to change.

## Known issues

- Hosts with _firewalld_ are untested. It may block the forwarded traffic of the machine.
- IPv6 is disabled between the host and the machine.
- Garuda machines and rendering on the GPU are not covered by the tests.

## Development

`nix develop` provides _uv_, the formatter and the pre-commit hooks. Run the unit tests with `uv run pytest` and all checks with `nix flake check`. The checks include a VM test (`tests/machine.nix`), which creates a machine and opens its desktop.

## See also

- [systemd-nspawn on the ArchWiki](https://wiki.archlinux.org/title/Systemd-nspawn)
- [Starting a nested KWin](https://community.kde.org/KWin/Wayland#Starting_a_nested_KWin)
- [llm-agents.nix](https://github.com/numtide/llm-agents.nix), the source of the `claude-code` package on NixOS

## License

systemd-claude is licensed under the [GNU General Public License](LICENSE), version 3 or later.
