# systemd-claude

systemd-claude runs [Claude Code](https://code.claude.com/docs) in [systemd-nspawn](https://www.freedesktop.org/software/systemd/man/latest/systemd-nspawn.html) machines with a KDE Plasma desktop. The desktop opens as a window on the host. Claude Code drives the same desktop from inside the machine with [agent-kwin](https://github.com/isac322/agent-kwin), so you can watch and use an application while it is being tested.

A machine is a container with its own root file system, network and user namespace. Claude Code can install packages and use _sudo_ in it without a password. On the host, root in the machine is an unprivileged UID. Only the directories you share are visible in the machine, and they are writable. See [Isolation](./isolation.md) for what this does and does not protect.

```text
host                                 machine "claude"
+----------------------------+       +------------------------------+
| compositor, such as KWin   |       | Claude Code                  |
|                            |       |   |  input, screenshots      |
|                            |       |   v  through agent-kwin      |
|   window  <----------------+-------+-- KWin, Plasma, applications |
|                            |       |                              |
| ~/projects  <--------------+-------+-> ~/projects                 |
|                            |       |                              |
| dnsmasq, iptables  <-------+-------+-- network                    |
+----------------------------+       +------------------------------+
```

A machine runs NixOS or Garuda Linux. On a NixOS host, machines can be declared in the configuration of the host. The command line tool creates machines on other distributions.

After the [installation](./installation.md), a session consists of two commands. Open the desktop:

```console
$ systemd-claude desktop claude
```

Then start Claude Code in a shared directory:

```console
$ cd ~/projects/example
$ systemd-claude run claude
```

See [Working with a machine](./usage.md) for details.
