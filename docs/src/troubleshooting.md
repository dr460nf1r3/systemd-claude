# Troubleshooting

`systemd-claude doctor` checks the host and the configuration of all machines. A line with `problem` has to be fixed before the machine works. A line with `note` names a feature that is not available, or something that may cause issues.

The journal of a machine is available on the host with `journalctl --machine=<name>`. Messages about the start of the machine itself are in the journal of `systemd-nspawn@<name>.service`.

## Permission denied in a share

The kernel refuses writes to a file if its group is not mapped into the machine. Only the primary group of `owner` and the group with the UID of `owner` are mapped by default. `stat --format=%g <file>` prints the group ID of the file. Add it to `share_gids` and restart the machine.

Files of other users are not writable, and there is no option to change this.

## No network in the machine

The _iptables_ rules are added when the machine starts. If the firewall of the host was reloaded since then, stop and start the machine.

If only some addresses fail, check the [network filter](./network.md).

## The desktop does not open

- `KWin needs a GPU for the desktop`: no AMD or Intel GPU was found, or `render_node` is `none`. List the available nodes with `ls /dev/dri/by-path/` and set `render_node` to one of them. For NVIDIA cards, see [NVIDIA cards](./configuration.md#nvidia-cards).
- KWin in the machine crashes when Claude Code takes a screenshot: the desktop of the host renders on another GPU than the machine. KWin in the machine needs the same one, so set `render_node` to it. A desktop without a window is not affected.
- `no wayland socket after 5 seconds`: the command was run outside of a Wayland session, or the compositor does not support the security-context protocol. The error names the journal with the reason.

## The desktop has disappeared

Closing the window ends the session. Run `systemd-claude desktop <name>` again.

## The machine did not boot in 60 seconds

`systemd-claude start` waits until the user session in the machine is ready. If this takes too long, the machine keeps running. Check `journalctl --machine=<name>` for failed units.

## create fails because the root directory already exists

A directory with the name of the machine is left in `/var/lib/machines/`, but its configuration is missing. This happens if `/var/lib/systemd-claude/` is not persistent, for example with a root file system in RAM. Keep both directories, or delete the old one with `machinectl remove <name>`.

> [!WARNING]
> `machinectl remove` deletes everything in the machine, including the login of Claude Code.

## Snapshots need Btrfs

The root directory of the machine is not a Btrfs subvolume. Either `/var/lib/machines/` is on another file system, or the directory was copied there without a subvolume. In the second case, create the machine again.

## create asks for another name

The UID range and the subnet are derived from the name of the machine. If two names result in the same range, one of them has to change.

## Known issues

- Hosts with _firewalld_ are untested. It may block the forwarded traffic of the machine.
- IPv6 is disabled between the host and the machine.
- Docker containers with `--privileged` are untested.
- Garuda Linux machines and rendering on a GPU are not covered by the automatic tests.
