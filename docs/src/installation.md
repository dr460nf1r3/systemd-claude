# Installation

## Requirements

- systemd, _sudo_, _acl_, _dnsmasq_, _iptables_, _ipset_, _iproute2_, Python 3.11 or later and util-linux 2.39 or later
- Shared directories on a file system that supports ID-mapped mounts, such as Btrfs, ext4 or XFS
- For the desktop, an AMD, Intel or [NVIDIA](./configuration.md#nvidia-cards) GPU and a Wayland compositor with the [security-context](https://wayland.app/protocols/security-context-v1) protocol, such as KWin
- For NixOS machines, Nix with flakes

The NixOS module brings the required programs with it.

## NixOS

Add the flake as an input:

```nix
{
  inputs.systemd-claude.url = "github:dr460nf1r3/systemd-claude";
}
```

To stay on a release instead of the latest commit, add its tag to the URL, for example `github:dr460nf1r3/systemd-claude/v1.2.0`.

Then import the host module and enable it:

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

where `owner` is the user who runs the machine. This declares the machine `claude`. See [NixOS machine](./nixos.md) for how to adjust it.

### Without a password

Set `passwordless` to `true` to start, stop and use the declared machines without the password for _sudo_. It adds rules for the `owner` of each machine, which only allow these commands with the name of this machine. Commands that change the configuration of a machine, delete it or read its journal still ask for the password. This includes `--ephemeral` and `--project-only`, because they create a temporary machine.

> [!NOTE]
> The rules are for `security.sudo`. They have no effect with `security.sudo-rs`.

## Other distributions

Install a checkout of the repository with [uv](https://docs.astral.sh/uv/):

```console
# UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin \
  uv tool install --python /usr/bin/python3 <checkout>
```

where `<checkout>` is the directory of the repository.

The systemd units of a machine run the program as root. It has to be in a directory that only root can write to, otherwise any program of your user could replace it.

To complete commands, options and machine names in fish, save the script that `systemd-claude completion fish` prints:

```console
$ systemd-claude completion fish > ~/.config/fish/completions/systemd-claude.fish
```

For Bash, load the output of `systemd-claude completion bash` in `~/.bashrc`. For Zsh, save the output of `systemd-claude completion zsh` as `_systemd-claude` in a directory of `$fpath`. The NixOS module installs the completions for all three shells.

No configuration of the host is required. The units, the firewall rules and the name server of a machine are created when it starts, and are removed when it stops.
