# Configuration

Every machine has a TOML file. Machines that the NixOS module declares are in `/etc/systemd-claude/<name>.toml`, machines created with `--image` are in `/var/lib/systemd-claude/<name>.toml`. A file in `/etc/systemd-claude/` takes precedence.

A changed configuration applies after a restart of the machine. `run`, `shell` and `desktop` restart it on their own if nothing is active in it. Otherwise they print a note and keep the machine as it is. A session, an open desktop and background jobs of Claude Code count as active. Do not edit the files in `/etc/systemd-claude/` on NixOS. Use the [NixOS options](./options.md) instead, which have the same names.

The name of a machine consists of up to 12 lowercase letters, digits and hyphens, and starts with a letter.

## Keys

| Key                | Default          | Content                                                                                                |
| ------------------ | ---------------- | ------------------------------------------------------------------------------------------------------ |
| `distro`           |                  | `nixos` or `garuda`                                                                                    |
| `image`            |                  | `<flake>#<configuration>`, a root directory or a tar archive                                           |
| `owner`            |                  | host user the shares are written as                                                                    |
| `guest_user`       | `"claude"`       | user in the machine                                                                                    |
| `shares`           | `[]`             | host directories, writable in the machine at the same path                                             |
| `read_only_shares` | `[]`             | host directories, readable in the machine at the same path                                             |
| `hidden_files`     | `[]`             | names of files in the shares that the machine cannot read                                              |
| `read_only_files`  | `[]`             | names of files in the shares that the machine cannot change                                            |
| `audit_files`      | `[]`             | names of files in the shares whose [changes are listed](#changed-files) after a run                    |
| `share_gids`       | `[]`             | further host group IDs whose files in the shares are writable                                          |
| `ports`            | `[]`             | TCP ports of the host's `127.0.0.1`, [forwarded](./host-services.md) into the machine                  |
| `port_rules`       | `[]`             | HTTP requests that `ports` accept, see [Limiting a port](./host-services.md#limiting-a-port)           |
| `allow_domains`    | `[]`             | if not empty, only these domains are reachable                                                         |
| `block_domains`    | `[]`             | domains that do not resolve                                                                            |
| `allow_networks`   | `[]`             | IPv4 networks that are always reachable                                                                |
| `block_networks`   | private networks | IPv4 networks that are not reachable                                                                   |
| `render_node`      | `"auto"`         | first AMD or Intel GPU, [`"nvidia"`](#nvidia-cards), `"none"`, or a path such as `/dev/dri/renderD128` |
| `window_size`      | `"1600x900"`     | width and height of the desktop                                                                        |
| `window_scale`     | `1.0`            | scaling of the desktop, from 0.5 to 4                                                                  |
| `kvm`              | `false`          | access to `/dev/kvm` of the host, for example for QEMU and NixOS tests                                 |
| `ephemeral`        | `false`          | whether all changes are lost when the machine stops                                                    |
| `project_only`     | `false`          | whether `run` [shares only the current project](./usage.md#sharing-a-single-project)                   |
| `memory`           | `""`             | limit of RAM, for example `"16G"` or `"50%"`                                                           |
| `cpus`             | `0`              | limit of CPU time in cores                                                                             |
| `tasks`            | `0`              | limit of processes and threads                                                                         |
| `notifications`    | `true`           | notification on the host when Claude Code finishes or asks                                             |
| `claude_args`      | `[]`             | arguments that `systemd-claude run` always passes to Claude Code                                       |
| `claude_config`    | `[]`             | entries of the owner's `~/.claude/`, read-only in the machine                                          |
| `claude_shares`    | `[]`             | [directories](#sessions-shared-with-the-host) in the owner's `~/.claude/`, writable                    |
| `packages`         | `[]`             | [packages](#packages-and-setup-script) to install                                                      |
| `setup`            | `""`             | [script](#packages-and-setup-script) that sets up the machine                                          |
| `prompt`           | `""`             | instructions that are added to the [system prompt](./usage.md#system-prompt)                           |

`distro`, `image` and `owner` are required. The paths in `shares` and `read_only_shares` must be absolute and cannot contain spaces, `:`, `\` or `%`.

## Skills and instructions from the host

`claude_config` lists files and directories in the `~/.claude/` directory of `owner`, for example:

```toml
claude_config = ["skills", "CLAUDE.md"]
```

They appear in `~/.claude/` in the machine and cannot be changed there. From a directory, every entry is linked on its own when the machine starts, so the machine can have further skills. If the machine already has a file or skill with the same name, it is kept and the one from the host is not used. The login stays separate. Names that start with a dot, such as `.credentials.json`, are refused.

Home Manager creates these files as links into `/nix/store/`. A Garuda Linux machine with `claude_config` therefore sees the `/nix/store/` of the host, read-only. This also makes programs available that skills and hooks start from there. A NixOS machine has its own store, so links from Home Manager do not work in it. Import the Home Manager configuration into the machine instead.

> [!NOTE]
> Every program in the machine can then read the installed software and the generated configuration files of the host. Secrets do not belong into the Nix store in any case, because every user of the host can read it.

If a hook or an MCP server needs a service of the host, [forward its port](./host-services.md).

## Sessions shared with the host

`claude_shares` lists directories in the `~/.claude/` directory of `owner` that the machine can write. To continue sessions of the host in the machine and the other way around, share the transcripts:

```toml
claude_shares = ["projects"]
```

The directory is mounted at `~/.claude/projects/` of `guest_user`, also if the user has another name than `owner`. Claude Code stores sessions by the path of the project, so the project has to be in `shares`. If the machine already has a directory with the same name, the mount hides it, but its files are kept.

An entry cannot be in `claude_config` as well. `hidden_files`, `read_only_files` and `audit_files` do not apply in these directories.

> [!NOTE]
> `projects` also contains the auto-memory of Claude Code. The machine can change it, and Claude Code on the host loads it later.

## Protected files

`hidden_files` and `read_only_files` contain names or patterns that apply in all shares, for example:

```toml
hidden_files = [".env", "*.pem"]
read_only_files = [".git/hooks", ".envrc"]
```

A pattern matches the last part of a path, so `.git/hooks` covers the hooks of every repository. `*` and `?` can be used in names. Links are skipped. The machine cannot read a hidden file, and neither can root in the machine.

> [!NOTE]
>
> - Only files that exist when the machine starts are covered. Restart the machine after creating one.
> - A read-only file is a protection against accidental changes. A program can still rename the directory above it and create a new file at the old path.
> - The content of a hidden file may exist in other places, such as the history of a Git repository.

All shares are searched on every start. This takes longer for directories with many files. Tools that install Git hooks fail in the machine if `.git/hooks` is read-only.

## Changed files

Some files in a share run with your permissions when you use them on the host. `audit_files` takes the same patterns as `hidden_files`, for example:

```toml
audit_files = [".git/hooks", ".git/config", ".envrc", ".vscode"]
```

When Claude Code exits, `run` lists the matching files that are new, changed or deleted, in all writable shares. Check them before you use Git, direnv or an editor in these directories. Nothing is reverted.

- Changes that you make on the host during the run are listed as well.
- Changes of `shell` and of background jobs are not listed.
- All writable shares are searched before and after every run, which takes longer for directories with many files.

## Resource limits

`memory`, `cpus` and `tasks` limit the machine as a whole, so that a large build cannot slow down the host. An empty value or 0 means no limit. If the machine reaches the memory limit, the kernel kills a process in it. Programs in the machine still see all cores and the full RAM of the host, so a build may start more jobs than the limit has room for.

## NVIDIA cards

In a window, KWin has to render on the same GPU as the compositor of the host. If that is an NVIDIA card, set `render_node` to `"nvidia"`. The machine then gets the render node of the card, `/dev/nvidiactl` and `/dev/nvidia0`. The card node in `/dev/dri/` is visible as well, because the driver requires it, but the machine cannot open it.

The machine needs the user space driver in the same version as the kernel module of the host. In a NixOS machine, use the packages of the host:

```nix
{
  hardware.graphics.extraPackages = host.config.hardware.graphics.extraPackages;
  environment.etc."egl/egl_external_platform.d".source =
    "/run/opengl-driver/share/egl/egl_external_platform.d";
}
```

where `host` is the entry of the host in `nixosConfigurations`. After an update of the driver, reboot the host before you open the desktop again.

## Packages and setup script

`packages` lists the packages that the machine needs, and `setup` is a Bash script for everything else:

```toml
packages = ["rustup", "nodejs"]
setup = """
rustup default stable
"""
```

Both are applied after the first start, and again after they have changed. The packages come first. `start` and `run` wait until both are done, so the first start takes longer.

- On Garuda Linux, the packages are installed with `pacman -Syu`, which also upgrades the machine.
- With the NixOS module, the packages of a NixOS machine are part of its system. `kdePackages.kate` and other nested names work, too. Other NixOS machines install them with `nix profile add`.
- Packages that you remove from the list stay installed, except with the NixOS module.

The script runs as `guest_user` and can use _sudo_. It has to work when it runs a second time. If a command fails, the script stops, a warning is shown and the script is repeated at the next start. The machine can be used in the meantime.

A machine with `ephemeral` loses the installed files when it stops, so both are applied at every start.

## Example

```toml
distro = "garuda"
image = "/home/alice/image-builder/mkosi.output/garuda-nspawn-mokka"
owner = "alice"
shares = ["/home/alice/projects"]
ports = [8080]
kvm = true
```

## Command line options

`systemd-claude create` writes the file from its options:

| Option              | Key                       |
| ------------------- | ------------------------- |
| `--image`           | `image`                   |
| `--distro`          | `distro`                  |
| `--share`           | `shares`                  |
| `--share-read-only` | `read_only_shares`        |
| `--hide`            | `hidden_files`            |
| `--protect`         | `read_only_files`         |
| `--audit`           | `audit_files`             |
| `--port`            | `ports`                   |
| `--port-rule`       | `port_rules`              |
| `--render-node`     | `render_node`             |
| `--window-size`     | `window_size`             |
| `--window-scale`    | `window_scale`            |
| `--kvm`             | `kvm`                     |
| `--ephemeral`       | `ephemeral`               |
| `--project-only`    | `project_only`            |
| `--memory`          | `memory`                  |
| `--cpus`            | `cpus`                    |
| `--tasks`           | `tasks`                   |
| `--allow-domain`    | `allow_domains`           |
| `--block-domain`    | `block_domains`           |
| `--allow-network`   | `allow_networks`          |
| `--guest-user`      | `guest_user`              |
| `--claude-config`   | `claude_config`           |
| `--claude-share`    | `claude_shares`           |
| `--package`         | `packages`                |
| `--setup`           | `setup`, read from a file |
| `--prompt`          | `prompt`                  |

`--share`, `--port` and the network options can be repeated. Without `--distro`, an image with a `#` is taken as NixOS and everything else as Garuda Linux. `owner` is the user who runs the command. The remaining keys can only be set in the file.
