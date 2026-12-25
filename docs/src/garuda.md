# Garuda Linux machine

A Garuda Linux machine is created from a root directory that [image-builder](https://gitlab.com/garuda-linux/tools/image-builder) builds. The images are not published, so you need to build one first.

## Building the image

In a checkout of image-builder, run:

```console
# ./build.sh nspawn mokka
```

where `mokka` is the edition. The result is the directory `mkosi.output/garuda-nspawn-mokka/`.

## Creating the machine

Create the machine from the directory:

```console
$ systemd-claude create garuda \
  --image <image_builder>/mkosi.output/garuda-nspawn-mokka --share ~/projects
```

where `<image_builder>` is the checkout of image-builder. This copies the image, updates all packages and installs `claude-code` and kwin-mcp, so it needs network access. If a step fails, the incomplete machine is deleted and you can run the command again.

The image is no longer needed afterwards. A tar archive of a root directory works as well.

## Updating

Stop the machine and run:

```console
$ systemd-claude stop garuda
$ systemd-claude update garuda
```

This takes a [snapshot](./usage.md#snapshots) if the machine is on Btrfs, starts the machine and runs _garuda-update_ in it. If the update breaks the machine, stop it and restore the snapshot.

> [!NOTE]
> kwin-mcp is installed in a virtual environment in `/opt/kwin-mcp/`, which _pacman_ does not update. After an update to a new minor version of Python, it has to be created again.

## Boot hooks

A machine boots without a kernel, an initramfs or a boot loader. The pacman hooks that maintain them would only slow down updates, so they are turned off. The directory `/etc/systemd-claude/pacman-hooks/` in the machine contains a link to `/dev/null` for each of them. To turn one on again, delete its link.
