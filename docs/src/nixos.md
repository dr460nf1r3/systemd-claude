# NixOS machine

The default configuration contains Plasma, Claude Code, agent-kwin and Git. It is exposed as `nixosConfigurations.claude-x86_64` and `nixosConfigurations.claude-aarch64`.

## Declared machine

If you use the [NixOS module](./installation.md#nixos), the machine `claude` is declared by default. It is installed when it is started for the first time, which takes longer than a normal start. If its configuration has changed, a running machine is restarted with the new system while the host switches to it. A machine with an active session or an open desktop is left alone. It is restarted at the next run after they have ended.

Add NixOS modules to adjust the default configuration:

```nix
{
  programs.systemd-claude.machines.claude.modules = [
    (
      { pkgs, ... }:
      {
        environment.systemPackages = [ pkgs.nodejs ];
        virtualisation.docker.enable = true;
      }
    )
  ];
}
```

Further machines are added as `machines.<name>`. Set `defaultMachine` to `false` if you do not want the machine `claude`.

To replace the default configuration, set `image` to the store path of another system that imports `nixosModules.guest`. The value of `guest_user` must match `systemd-claude.user` in that system.

## Machine from the command line

On other hosts with Nix, create a machine from the flake and share a directory with it:

```console
$ systemd-claude create claude --image <checkout>#claude-x86_64 --share ~/projects
```

where `<checkout>` is the directory of the repository. On aarch64, use `claude-aarch64`.

To adjust the configuration, extend it in your own flake with `nixosConfigurations.claude-x86_64.extendModules` and pass that one to `--image`. If it sets `systemd-claude.user`, pass the same name to `--guest-user`.

After changing the configuration, stop the machine and install the new system:

```console
$ systemd-claude stop claude
$ systemd-claude update claude
```

## What is left out

To keep the machine small, the default configuration turns off KDE PIM, speech output, the screen reader Orca, documentation and the Qt 5 integration. Each of them can be enabled with its NixOS option. Several KDE applications such as Okular are left out as well. They are listed in `environment.plasma6.excludePackages`.

## Prebuilt binaries

Binaries from _npm_, _pip_ and similar sources expect the dynamic loader in `/lib64`. [nix-ld](https://github.com/nix-community/nix-ld) provides it. If a binary fails because of a missing library, add the library to `programs.nix-ld.libraries`.

## Nix in the machine

The machine has its own Nix store, so builds in the machine do not appear in the store of the host. To run NixOS tests or QEMU in the machine, set `kvm` to `true`.
