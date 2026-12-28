# systemd-claude

[![Check](https://github.com/dr460nf1r3/systemd-claude/actions/workflows/check.yml/badge.svg)](https://github.com/dr460nf1r3/systemd-claude/actions/workflows/check.yml)
[![Documentation](https://img.shields.io/badge/documentation-GitHub%20Pages-cba6f7)](https://dr460nf1r3.github.io/systemd-claude/)
[![Built with Nix](https://img.shields.io/static/v1?logo=nixos&logoColor=white&label=&message=Built%20with%20Nix&color=41439a)](https://builtwithnix.org)
[![License: GPL v3+](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-3776ab?logo=python&logoColor=white)](https://www.python.org)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Commitizen friendly](https://img.shields.io/badge/commitizen-friendly-brightgreen.svg)](https://commitizen-tools.github.io/commitizen/)
[![Renovate enabled](https://img.shields.io/badge/renovate-enabled-brightgreen?logo=renovate&logoColor=white)](https://docs.renovatebot.com)

systemd-claude runs [Claude Code](https://code.claude.com/docs) in [systemd-nspawn](https://www.freedesktop.org/software/systemd/man/latest/systemd-nspawn.html) machines with a KDE Plasma desktop. The desktop opens as a window on the host. Claude Code drives the same desktop from inside the machine with [agent-kwin](https://github.com/isac322/agent-kwin), so you can watch and use an application while it is being tested.

A machine is a container with its own user namespace, and runs NixOS or Garuda Linux. Claude Code can use _sudo_ in it without a password, but root in the machine is an unprivileged UID on the host.

See the [documentation](https://dr460nf1r3.github.io/systemd-claude/) for the requirements, Garuda Linux machines, the network filter and all options.

## Installation

On NixOS, add this flake as the input `systemd-claude`, import its host module and enable it:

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

For other distributions, see [Installation](https://dr460nf1r3.github.io/systemd-claude/installation.html#other-distributions).

## Usage

Open the desktop of the machine `claude`, then run Claude Code in a shared directory:

```console
$ systemd-claude desktop claude
$ cd ~/projects/example
$ systemd-claude run claude
```

> [!WARNING]
> Shares are writable. Claude Code can change Git hooks, build scripts and `.envrc` files in them, and these run with your permissions when you use them on the host. See [Isolation](https://dr460nf1r3.github.io/systemd-claude/isolation.html).

## Development

`nix develop` provides the tools, and `nix flake check` runs all checks. See [Development](https://dr460nf1r3.github.io/systemd-claude/development.html) for details and for how to add a distribution.

## License

systemd-claude is licensed under the [GNU General Public License](LICENSE), version 3 or later.
