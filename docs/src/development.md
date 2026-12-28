# Development

`nix develop` provides _uv_, the formatter and the pre-commit hooks.

| Command                                   | Effect                    |
| ----------------------------------------- | ------------------------- |
| `nix fmt`                                 | formats all files         |
| `uv run pytest`                           | runs the unit tests       |
| `nix build .#docs`                        | builds this documentation |
| `nix build .#checks.x86_64-linux.machine` | runs the VM test          |
| `nix flake check`                         | runs all checks           |

The VM test in `tests/machine.nix` creates a machine, opens its desktop and lets agent-kwin type into an application. It needs KVM and about 6 GiB of RAM.

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org).

## Adding a distribution

Everything that depends on the distribution of a machine is in one class in `src/systemd_claude/distros/`. The base class `Distro` in `base.py` describes what it has to provide:

| Member                    | Purpose                                                                   |
| ------------------------- | ------------------------------------------------------------------------- |
| `install()`               | installs the image into the empty root directory                          |
| `socket_proxyd`           | path of _systemd-socket-proxyd_ in the machine                            |
| `prompt`                  | tells Claude Code how to install packages                                 |
| `files`                   | files of the package that are mounted into the machine                    |
| `build_package_command()` | returns the command that installs `packages`                              |
| `uses_host_store`         | whether `claude_config` adds the host's `/nix/store/`                     |
| `update_command`          | command that updates the machine from inside, empty if the image is built |
| `build_image()`           | builds the image as the user, by default the image is used as it is       |
| `is_declared()`           | whether the image is installed again when it changes                      |
| `is_installed()`          | whether the machine already contains the image                            |

Only `install()`, `socket_proxyd` and `prompt` are required. After `install()`, the machine must have the following:

- a user with the name `guest_user`, the UID and GID 1000, _sudo_ without a password and lingering enabled
- Claude Code and agent-kwin in the `PATH`, and `/etc/systemd-claude/mcp.json`
- the user unit `systemd-claude-desktop.service`
- `systemd-networkd.service` and `systemd-resolved.service` enabled, and no display manager

Add the class to `DISTROS` in `distros/__init__.py`, its name to `DISTRO_NAMES` in `config.py` and to the option `distro` in `nix/modules/host.nix`.

## Documentation

The pages are in `docs/src/` and are built with [mdBook](https://rust-lang.github.io/mdBook/). The page [NixOS options](./options.md) is generated from `nix/modules/host.nix`. A push to `main` publishes the documentation.
