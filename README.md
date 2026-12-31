<div align="center">

<img src="docs/logo.svg" alt="The logo of systemd-claude" width="128">

# systemd-claude

Claude Code in systemd-nspawn machines with a KDE Plasma desktop.

[![Check](https://github.com/dr460nf1r3/systemd-claude/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/dr460nf1r3/systemd-claude/actions/workflows/check.yml)
[![Release](https://img.shields.io/github/v/release/dr460nf1r3/systemd-claude?label=Release)](https://github.com/dr460nf1r3/systemd-claude/releases/latest)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/License-GPL--3.0--or--later-blue)](LICENSE)

[Install](https://dr460nf1r3.github.io/systemd-claude/installation.html) · [Documentation](https://dr460nf1r3.github.io/systemd-claude/) · [Releases](https://github.com/dr460nf1r3/systemd-claude/releases)

</div>

## Features

systemd-claude runs [Claude Code](https://code.claude.com/docs) in [systemd-nspawn](https://www.freedesktop.org/software/systemd/man/latest/systemd-nspawn.html) machines with a KDE Plasma desktop. The desktop opens as a window on the host. Claude Code drives the same desktop from inside the machine with [agent-kwin](https://github.com/isac322/agent-kwin), so you can watch and use an application while it is being tested.

A machine is a container with its own user namespace, and runs NixOS or Garuda Linux. Claude Code can use _sudo_ in it without a password, but root in the machine is an unprivileged UID on the host.

- Share only chosen directories with a machine, writable or read-only.
- Filter the network by domain and address, and forward single ports of the host.
- Run tasks in the background, and get a notification on the host when Claude Code finishes or asks something.
- Start and follow sessions from a phone or browser with Remote Control.
- Take snapshots of a machine, or run Claude Code in a temporary copy.
- Declare machines in the NixOS configuration, or create them with the command line tool on other distributions.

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

To start sessions from the Claude app or [claude.ai/code](https://claude.ai/code) instead, each in its own Git worktree, run the following command and leave it open:

```console
$ systemd-claude run claude remote-control --spawn worktree
```

See [Remote Control](https://dr460nf1r3.github.io/systemd-claude/usage.html#remote-control) for the requirements.

> [!WARNING]
> Shares are writable. Claude Code can change Git hooks, build scripts and `.envrc` files in them, and these run with your permissions when you use them on the host. See [Isolation](https://dr460nf1r3.github.io/systemd-claude/isolation.html).

## Development

`nix develop` provides the tools, and `nix flake check` runs all checks. See [Development](https://dr460nf1r3.github.io/systemd-claude/development.html) for details and for how to add a distribution.

## License

systemd-claude is licensed under the [GNU General Public License](LICENSE), version 3 or later.
