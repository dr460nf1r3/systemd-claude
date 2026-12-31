# How it works

systemd-claude does not run a daemon. It writes units for systemd, and `systemd-nspawn@<name>.service` runs the machine. Everything it creates for a running machine is in `/run/`, so nothing is left after a reboot.

## Start of a machine

1. If the NixOS module declares the machine and its system has changed, the new system is copied into the machine.
2. `/run/systemd/nspawn/<name>.nspawn` and a drop-in for `systemd-nspawn@<name>.service` are written.
3. Before the machine starts, the shares are mounted with an ID mapping.
4. After the start, the network interface, the firewall rules and the name server are set up.
5. The command waits until the user session in the machine is ready.

## Users

The machine runs in a user namespace with 65536 UIDs, which start at an offset derived from its name. Root in the machine therefore has no privileges on the host.

The shares are mounted with an [ID-mapped mount](https://man7.org/linux/man-pages/man2/mount_setattr.2.html). It maps the `owner` on the host to the user in the machine. All other users are not mapped, and the kernel refuses to write their files. The shares are opened with the permissions of the `owner`, so a link in their place cannot lead to a directory that only root can reach.

## Network

The host and the machine are connected by a pair of virtual interfaces. The interface on the host is named `ve-<name>`. Each machine gets a subnet with two usable addresses from `10.91.0.0/18`, and the host translates its connections with NAT. The [network filter](./network.md) is a chain in _iptables_ with the name `systemd-claude-<name>`.

## Exchange directory

`/run/systemd-claude/<name>/` belongs to root, and an ACL lets the `owner` enter it. Only `exchange/` in it is writable for the `owner`. On the host, `/run/systemd-claude/<name>/exchange/` is `/run/systemd-claude/` in the machine. It contains the sockets of forwarded ports, the Wayland socket and the socket for notifications.

## Desktop

`systemd-claude desktop` creates a Wayland socket with the security-context protocol and places it in the exchange directory. The compositor of the host treats every client on this socket as sandboxed.

In the machine, KWin connects to this socket and shows its output as a window. Plasma and all applications connect to KWin in the machine, whose own socket is `wayland-1`. agent-kwin talks to the same KWin, so its input and yours end up in one session.

## Docker in the machine

A container runtime needs to mount _sysfs_. In a user namespace, the kernel only allows this if a complete _sysfs_ is already visible, and systemd-nspawn hides parts of `/sys`. The host therefore mounts a second _sysfs_ from an empty network namespace, and binds it read-only to `/run/systemd-claude-sysfs/` in the machine.

## Snapshots

The root directory of a machine is a Btrfs subvolume in `/var/lib/machines/`. A snapshot is created with `machinectl clone` and named `<name>@<label>`. `machinectl` includes nested subvolumes, which `btrfs subvolume snapshot` leaves out. `systemd-tmpfiles` creates some of them in the machine, such as `/var/lib/portables/`.

## See also

- `systemd-nspawn(1)` and `systemd.nspawn(5)`
- [systemd-nspawn on the ArchWiki](https://wiki.archlinux.org/title/Systemd-nspawn)
- [Starting a nested KWin](https://community.kde.org/KWin/Wayland#Starting_a_nested_KWin)
