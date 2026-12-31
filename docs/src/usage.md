# Working with a machine

Run `systemd-claude` as your user. It calls _sudo_ where root is needed.

## Claude Code

Change to a directory in one of the shares and run:

```console
$ systemd-claude run claude
```

where `claude` is the name of the machine. The machine is started if it is not running yet. Outside of the shares the command fails, because the directory does not exist in the machine.

Log in on the first run. The login is stored in the machine, so every machine needs its own. Further arguments are passed to Claude Code, for example `systemd-claude run claude --continue`. Arguments that should always be passed belong in `claude_args`.

## Own start scripts

If Claude Code needs environment variables or helper programs, pass a Bash script with `--wrapper` before the name of the machine. It runs in the machine and starts Claude Code with `"$@"`:

```console
$ systemd-claude run --wrapper 'export EDITOR=vim; "$@"' claude
```

Variables that are exported there do not reach a session after it has moved to the [background](#background-jobs). Pass them with `--env` instead, which can be repeated:

```console
$ systemd-claude run --env EDITOR=vim claude
```

Do not use `--env` for secrets. The values are visible in the list of processes, on the host and in the machine.

## Background jobs

To start Claude Code in the background, pass `--bg` and the task:

```console
$ systemd-claude run claude --bg "update the dependencies and run the tests"
```

To move an open session to the background, enter `/bg`, or press `←` while the prompt is empty. Wait until the overview of Claude Code is shown, then close the terminal. If a tool or request is still running, press `←` a second time to move the session right away.

A session in the background keeps running after the command has returned and after the terminal is closed. If you close the terminal without moving the session, it ends. Continue it with `systemd-claude run claude --continue`.

To return to the session of the current directory, run:

```console
$ systemd-claude attach claude
```

If there are several, this opens the overview with the sessions of the directory. `systemd-claude jobs claude` opens the overview with all of them. To work with a single one, add an action and its ID:

| Command                                  | Effect                   |
| ---------------------------------------- | ------------------------ |
| `systemd-claude jobs claude attach <id>` | opens the session        |
| `systemd-claude jobs claude logs <id>`   | shows its output         |
| `systemd-claude jobs claude stop <id>`   | stops it                 |
| `systemd-claude jobs claude rm <id>`     | removes it from the list |

Stopping the machine ends all jobs. Claude Code ends the process of a finished job after about an hour, `attach` starts it again.

## Remote Control

With [Remote Control](https://code.claude.com/docs/en/remote-control), you start and follow sessions from the Claude app or [claude.ai/code](https://claude.ai/code), while Claude Code runs in the machine. Change to a Git repository in one of the shares, run the following command and leave it open:

```console
$ systemd-claude run claude remote-control --spawn worktree
```

With `--spawn worktree`, each new session gets its own Git worktree, so parallel tasks do not overwrite each other. Without it, all sessions work in the same directory. The first session always uses the current directory. `systemd-claude run claude remote-control --help` lists all options.

Claude Code in the machine has to be signed in with a claude.ai account that has a subscription, as API keys do not work. Run `systemd-claude run claude` once and enter `/login` if necessary. At the first start, the command asks you to confirm Remote Control and to trust the directory.

- Closing the terminal ends the server. Its sessions are offline until you start it again.
- `claude_args` do not apply, because Remote Control does not accept the options of a normal session. Add options such as `--permission-mode` after `remote-control` instead.
- The description of the machine is added at the start of each session, and not to the system prompt.
- agent-kwin is added to the MCP servers of the user in the machine, and stays there.
- With `allow_domains`, the domains of Claude have to be allowed, see [Network filter](./network.md).

To continue a session that is already open on another device, enter `/remote-control` in it.

## Notifications

The desktop of the host shows a notification when Claude Code has finished or waits for an answer. systemd-claude passes hooks for this with `--settings`. To turn notifications off, set `notifications` to `false`. This is also necessary if you pass `--settings` yourself.

## System prompt

`systemd-claude run` adds a description of the machine to the system prompt of Claude Code. It names the shares, the network limits and the desktop, and says that _sudo_ and the package manager can be used. The text follows from the configuration of the machine. To show it, run:

```console
$ systemd-claude prompt claude
```

Set `prompt` to add your own instructions after it. Use it instead of passing `--append-system-prompt` yourself.

## Desktop

To open the desktop in a window, run:

```console
$ systemd-claude desktop claude
```

Applications that Claude Code starts appear in this window, and agent-kwin sends its input to the same session. You can use the mouse and the keyboard in the window at the same time.

Accessibility is switched on in the desktop, so agent-kwin can read the controls of applications and does not depend on screenshots alone.

> [!NOTE]
> Closing the window ends the desktop session and all applications in it. Minimize the window if Claude Code is still using it.

If the desktop is not open, `systemd-claude run` starts it without a window, so that Claude Code can always test graphical applications. Opening the window ends this desktop and starts a new one, because KWin cannot move a running session into a window. Applications that Claude Code has opened are closed. To start the desktop without a window yourself, add `--headless`.

`systemd-claude screenshot claude` saves a picture of the desktop in the current directory of the host. It works with and without a window.

The host and the machine have separate clipboards. `systemd-claude clipboard claude push` copies the clipboard of the host to the machine, and `pull` copies it back. Text and PNG images are supported.

The size and the scaling are set with `window_size` and `window_scale`. They apply when the desktop is started the next time after the restart of the machine.

## Shell

Run a login shell in the current directory with `systemd-claude shell claude`, or a single command:

```console
$ systemd-claude shell claude make test
```

If a program leaves processes behind that ignore `SIGTERM`, they are killed after five seconds. The exit status is 1 in this case, even if the program itself was successful.

## Files

Shares have the same path in the machine as on the host. New files belong to the `owner` of the machine on the host. Everything outside of the shares stays in the machine.

Directories in `read_only_shares` can be read, but not changed. Root in the machine cannot change them either. Use them for reference code and documentation. A read-only directory can be inside of a writable share.

## Docker

Docker works in the machine. On NixOS, enable `virtualisation.docker.enable` in its configuration.

Images are stored with the _overlayfs_ snapshotter of containerd. On NixOS, this is set in the default configuration. Docker 29 and later also use it on other distributions, unless an older installation was upgraded.

## Snapshots

A snapshot contains the whole machine, including installed packages, the home directory and the login of Claude Code. The shares are not part of it. The directory `/var/lib/machines/` has to be on Btrfs, and the machine has to be stopped:

```console
$ systemd-claude stop claude
$ systemd-claude snapshot claude before_test
```

where `before_test` is the label. Without a label, the date and time are used. `systemd-claude snapshots claude` lists the snapshots.

To go back to a snapshot, stop the machine and run:

```console
$ systemd-claude restore claude before_test
```

> [!WARNING]
> This deletes the present state of the machine. If you may still need it, take another snapshot first.

The snapshot is kept and can be restored again. A machine that is declared in the NixOS module gets the declared system on its next start, so there a snapshot only brings back the data.

`systemd-claude update` takes a snapshot on its own before it changes anything. Its label starts with `update-`, and the last three of them are kept. On other file systems than Btrfs, the update runs without a snapshot.

Snapshots share their data with the machine, so a new one takes almost no space. It grows as the machine changes. Delete those you no longer need with `systemd-claude remove-snapshot claude <label>`.

## Copying a machine

`clone` creates a new machine with the content and the configuration of another one, including the login of Claude Code:

```console
$ systemd-claude stop claude
$ systemd-claude clone claude experiment
```

where `experiment` is the name of the new machine. Add `--snapshot <label>` to copy a snapshot. In this case, the machine can keep running. On Btrfs, both machines share the data that they have in common. On other file systems, everything is copied.

The new machine is not declared in the NixOS module. Its configuration is in `/var/lib/systemd-claude/experiment.toml`.

## Throwaway machines

To run Claude Code in a temporary copy of a machine, add `--ephemeral` directly after its name:

```console
$ systemd-claude run claude --ephemeral
```

The copy contains the login and all installed programs, and is deleted when Claude Code exits. Changes in the shares are kept. On Btrfs, the original can keep running and several copies can run at the same time. On other file systems, the original has to be stopped and everything is copied.

If the host crashes in the meantime, the copy remains. `systemd-claude list` shows it with a name that starts with `tmp-`, and `systemd-claude remove` deletes it.

To discard the changes of a machine on every stop, set `ephemeral` to `true` in its configuration. Log in to Claude Code before that, otherwise the login is lost as well. Turn the setting off to update the machine.

## Sharing a single project

To give Claude Code access to the current project only, add `--project-only` after the name of the machine:

```console
$ systemd-claude run claude --project-only
```

This runs it in a temporary copy like `--ephemeral`, but the Git repository that contains the current directory is its only share. Outside of a repository, it is the current directory. To do this on every run, set `project_only` to `true`. `shell` and `desktop` still use the machine with all shares.

- Other shares are missing in the copy, also those in `claude_shares`. The transcript of the session is then deleted with the copy.
- A Git worktree needs the main repository. If that is in another directory, Git does not work in the copy.
- Background jobs are not possible.

## Commands

| Command                                         | Effect                                                                              |
| ----------------------------------------------- | ----------------------------------------------------------------------------------- |
| `systemd-claude create <name>`                  | creates a machine                                                                   |
| `systemd-claude clone <name> <new_name>`        | copies a stopped machine to a new one                                               |
| `systemd-claude run <name> [arguments]`         | runs Claude Code in the current directory                                           |
| `systemd-claude jobs <name> [action] [id]`      | lists background jobs, or opens or ends one                                         |
| `systemd-claude attach <name> [id]`             | opens the background job of the current directory                                   |
| `systemd-claude shell <name> [command]`         | runs a shell or a command in the current directory                                  |
| `systemd-claude desktop <name>`                 | opens the desktop in a window                                                       |
| `systemd-claude clipboard <name> push`          | copies the clipboard to the machine, or back with `pull`                            |
| `systemd-claude screenshot <name> [file]`       | saves a picture of the desktop on the host                                          |
| `systemd-claude start <name>`                   | starts a machine and waits until it has booted                                      |
| `systemd-claude status <name>`                  | shows the state of a machine                                                        |
| `systemd-claude blocked <name>`                 | lists domains that the filter refused                                               |
| `systemd-claude logs <name> [options]`          | shows the journal of a machine                                                      |
| `systemd-claude stop <name>`                    | stops a machine                                                                     |
| `systemd-claude update <name>`                  | takes a snapshot of a stopped machine and updates it                                |
| `systemd-claude snapshot <name> [label]`        | takes a snapshot of a stopped machine                                               |
| `systemd-claude snapshots <name>`               | lists the snapshots of a machine                                                    |
| `systemd-claude restore <name> <label>`         | replaces a stopped machine with a snapshot                                          |
| `systemd-claude remove-snapshot <name> <label>` | deletes a snapshot                                                                  |
| `systemd-claude prompt <name>`                  | shows the addition to the system prompt                                             |
| `systemd-claude remove <name>`                  | deletes a machine, its snapshots and the login of Claude Code, and keeps the shares |
| `systemd-claude list`                           | lists the machines                                                                  |
| `systemd-claude completion <shell>`             | prints the completion script for `bash`, `fish` or `zsh`                            |
| `systemd-claude doctor`                         | checks whether the host can run machines                                            |

`machinectl` and `journalctl --machine=<name>` work as with any other nspawn machine.

## State and logs

`systemd-claude status claude` shows what is active in the machine, its address, shares, snapshots and disk space. The value of the disk space includes data that snapshots share with the machine.

`systemd-claude logs claude` shows the journal of the machine, also after it has stopped. Options of `journalctl(1)` can be added, for example `systemd-claude logs claude --boot --priority=err`.
