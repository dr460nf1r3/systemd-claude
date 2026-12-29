# Isolation

A machine keeps Claude Code away from your home directory, your credentials and your network. It shares the kernel with the host, so it is not as strong a boundary as a virtual machine.

> [!WARNING]
> Shares are writable. Claude Code can change Git hooks, build scripts and `.envrc` files in them, and these run with your permissions when you use them on the host.

## What a machine cannot reach

- Files outside of the shares
- Files in the shares that belong to other users, for writing
- Services on the host, except for [forwarded ports](./host-services.md)
- Private networks, unless they are in `allow_networks`
- Privileged Wayland protocols, if the compositor refuses them to sandboxed clients

## What a machine can reach

- The internet, unless `allow_domains` is set
- Everything in the shares, including credentials in files such as `.env`, unless they are in [`hidden_files`](./configuration.md#protected-files)
- The directories in [`claude_shares`](./configuration.md#sessions-shared-with-the-host), for writing
- The `/nix/store/` of the host, if `claude_config` is set for a machine that does not run NixOS
- The kernel of the host, as with any container
- The GPU driver of the host through the render node. Set `render_node` to `none` to prevent this. The desktop does not work then, because KWin needs a render node.
- The KVM code of the kernel, if `kvm` is set
- The clipboard of the host, while a window of the machine has the focus. The desktop of the machine does not use it. A program can open its own window on the host through the Wayland socket and read the clipboard, but this window is visible to you.

## Reducing the exposure

Share single projects instead of a directory with all of them, or use [`project_only`](./usage.md#sharing-a-single-project). Commit your work before a session, so that `git diff` shows what has changed. `git status` does not show changes in `.git/hooks/`, but [`audit_files`](./configuration.md#changed-files) lists them after a run.

If you forward a port, limit it to the requests that the machine needs with [`port_rules`](./host-services.md#limiting-a-port).

If the projects contain confidential data, set `allow_domains`. Without it, a program in the machine can send the content of the shares to any server on the internet.
