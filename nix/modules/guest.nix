{ self, llm-agents }:
{
  config,
  lib,
  pkgs,
  ...
}:
let
  inherit (pkgs.stdenv.hostPlatform) system;

  cfg = config.systemd-claude;

  # Wins over the mkDefault of the Plasma module, loses against a plain value of the user
  overridePlasma = lib.mkOverride 900;
in
{
  options.systemd-claude.user = lib.mkOption {
    type = lib.types.str;
    default = "claude";
    description = "User that Claude Code and the desktop run as.";
  };

  config = {
    boot.isNspawnContainer = true;

    networking = {
      hostName = lib.mkDefault "systemd-claude";
      useHostResolvConf = false;
      useNetworkd = true;
      useDHCP = false;
      # The host's iptables rules already filter the only interface
      firewall.enable = false;
    };

    services = {
      resolved.enable = true;
      desktopManager.plasma6 = {
        enable = true;
        enableQt5Integration = lib.mkDefault false;
      };

      fwupd.enable = overridePlasma false;
      geoclue2.enable = overridePlasma false;
      orca.enable = overridePlasma false;
      power-profiles-daemon.enable = overridePlasma false;
      speechd.enable = overridePlasma false;

      # For Plasma only the Orca module enables it, and kwin-mcp reads applications through it
      gnome.at-spi2-core.enable = true;

      pipewire.enable = true;
    };

    users = {
      groups.${cfg.user}.gid = 1000;

      users.${cfg.user} = {
        isNormalUser = true;
        uid = 1000;
        group = cfg.user;
        extraGroups = [ "wheel" ];
        linger = true;
      };
    };

    # KWin and the applications need Mesa for the render node, containers get none by default
    hardware.graphics.enable = true;

    documentation.enable = lib.mkDefault false;

    programs = {
      kde-pim.enable = overridePlasma false;
      # Prebuilt binaries, such as those from npm and pip, expect the loader in /lib64
      nix-ld.enable = lib.mkDefault true;
    };

    security.sudo.wheelNeedsPassword = false;

    environment = {
      plasma6.excludePackages = with pkgs.kdePackages; [
        elisa
        khelpcenter
        krdp
        okular
        plasma-browser-integration
        plasma-workspace-wallpapers
      ];

      systemPackages = [
        llm-agents.packages.${system}.claude-code
        self.packages.${system}.kwin-mcp
        pkgs.git
      ];

      etc."systemd-claude/mcp.json".source = ../../src/systemd_claude/data/mcp.json;
      # container-config.nix sets it to the host's daemon, this machine has its own store
      variables.NIX_REMOTE = lib.mkForce "";
    };

    systemd.user.services = {
      systemd-claude-desktop = {
        description = "Plasma desktop in a window on the host";
        unitConfig.ConditionPathExists = "/run/systemd-claude/wayland-0";

        environment = {
          WAYLAND_DISPLAY = "/run/systemd-claude/wayland-0";
          XDG_SESSION_TYPE = "wayland";
          XDG_CURRENT_DESKTOP = "KDE";
          KWIN_SCREENSHOT_NO_PERMISSION_CHECKS = "1";
          # The unit's own PATH would hide the login shell's
          PATH = lib.mkForce null;
        };

        serviceConfig = {
          ExecStartPre = "-${pkgs.systemd}/bin/busctl --user set-property org.a11y.Bus /org/a11y/bus org.a11y.Status IsEnabled b true";
          ExecStart = ''${lib.getExe pkgs.bash} -lc "exec startplasma-wayland"'';
          ExecStopPost = "-${pkgs.systemd}/bin/systemctl --user stop plasma-workspace.target plasma-kwin_wayland.service";
        };
      };

      plasma-kwin_wayland = {
        overrideStrategy = "asDropin";
        environment = {
          # startplasma does not pass WAYLAND_DISPLAY on to the units
          WAYLAND_DISPLAY = "/run/systemd-claude/wayland-0";
          PATH = lib.mkForce null;
        };

        serviceConfig.ExecStart = [
          ""
          "${pkgs.kdePackages.kwin}/bin/kwin_wayland_wrapper --xwayland --no-lockscreen --width 1600 --height 900"
        ];
      };
    };

    # Keeps image layers out of nested Btrfs subvolumes
    virtualisation.docker.daemon.settings = {
      features.containerd-snapshotter = lib.mkDefault true;
      storage-driver = lib.mkDefault "overlayfs";
    };

    nix.settings.experimental-features = [
      "flakes"
      "nix-command"
    ];

    nixpkgs.config.allowUnfree = true;
  };
}
