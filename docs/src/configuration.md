# Configuration

Every machine has a TOML file. Machines that the NixOS module declares are in `/etc/systemd-claude/<name>.toml`, machines created with `--image` are in `/var/lib/systemd-claude/<name>.toml`. A file in `/etc/systemd-claude/` takes precedence.

Changes apply when the machine is started the next time. Do not edit the files in `/etc/systemd-claude/` on NixOS. Use the [NixOS options](./options.md) instead, which have the same names.

The name of a machine consists of up to 12 lowercase letters, digits and hyphens, and starts with a letter.

## Keys

| Key                | Default          | Content                                                                      |
| ------------------ | ---------------- | ---------------------------------------------------------------------------- |
| `distro`           |                  | `nixos` or `garuda`                                                          |
| `image`            |                  | `<flake>#<configuration>`, a root directory or a tar archive                 |
| `owner`            |                  | host user the shares are written as                                          |
| `guest_user`       | `"claude"`       | user in the machine                                                          |
| `shares`           | `[]`             | host directories, writable in the machine at the same path                   |
| `read_only_shares` | `[]`             | host directories, readable in the machine at the same path                   |
| `share_gids`       | `[]`             | further host group IDs whose files in the shares are writable                |
| `ports`            | `[]`             | TCP ports of the host's `127.0.0.1`, forwarded into the machine              |
| `allow_domains`    | `[]`             | if not empty, only these domains are reachable                               |
| `block_domains`    | `[]`             | domains that do not resolve                                                  |
| `allow_networks`   | `[]`             | IPv4 networks that are always reachable                                      |
| `block_networks`   | private networks | IPv4 networks that are not reachable                                         |
| `render_node`      | `"auto"`         | first AMD or Intel GPU, `"none"`, or a path such as `/dev/dri/renderD128`    |
| `kvm`              | `false`          | access to `/dev/kvm` of the host, for example for QEMU and NixOS tests       |
| `memory`           | `""`             | limit of RAM, for example `"16G"` or `"50%"`                                 |
| `cpus`             | `0`              | limit of CPU time in cores                                                   |
| `tasks`            | `0`              | limit of processes and threads                                               |
| `claude_args`      | `[]`             | arguments that `systemd-claude run` always passes to Claude Code             |
| `prompt`           | `""`             | instructions that are added to the [system prompt](./usage.md#system-prompt) |

`distro`, `image` and `owner` are required. The paths in `shares` and `read_only_shares` must be absolute and cannot contain spaces, `:`, `\` or `%`.

## Resource limits

`memory`, `cpus` and `tasks` limit the machine as a whole, so that a large build cannot slow down the host. An empty value or 0 means no limit. If the machine reaches the memory limit, the kernel kills a process in it. Programs in the machine still see all cores and the full RAM of the host, so a build may start more jobs than the limit has room for.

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

| Option              | Key                |
| ------------------- | ------------------ |
| `--image`           | `image`            |
| `--distro`          | `distro`           |
| `--share`           | `shares`           |
| `--share-read-only` | `read_only_shares` |
| `--port`            | `ports`            |
| `--render-node`     | `render_node`      |
| `--kvm`             | `kvm`              |
| `--memory`          | `memory`           |
| `--cpus`            | `cpus`             |
| `--tasks`           | `tasks`            |
| `--allow-domain`    | `allow_domains`    |
| `--block-domain`    | `block_domains`    |
| `--allow-network`   | `allow_networks`   |
| `--guest-user`      | `guest_user`       |
| `--prompt`          | `prompt`           |

`--share`, `--port` and the network options can be repeated. Without `--distro`, an image with a `#` is taken as NixOS and everything else as Garuda Linux. `owner` is the user who runs the command. The remaining keys can only be set in the file.
