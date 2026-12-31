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

      # For Plasma only the Orca module enables it, and agent-kwin reads applications through it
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
        self.packages.${system}.agent-kwin
        pkgs.git
        pkgs.wl-clipboard
      ];

      etc."systemd-claude/mcp.json".source = ../../src/systemd_claude/data/mcp.json;
      # container-config.nix sets it to the host's daemon, this machine has its own store
      variables.NIX_REMOTE = lib.mkForce "";
    };

    systemd.user.services = {
      systemd-claude-desktop = {
        description = "Plasma desktop for Claude Code";

        environment = {
          XDG_SESSION_TYPE = "wayland";
          XDG_CURRENT_DESKTOP = "KDE";
          KWIN_SCREENSHOT_NO_PERMISSION_CHECKS = "1";
          # The unit's own PATH would hide the login shell's
          PATH = lib.mkForce null;
        };

        serviceConfig = {
          EnvironmentFile = "/run/systemd-claude/desktop.env";
          # Only KWin may use the socket of the host, otherwise Plasma draws on the host's desktop
          UnsetEnvironment = "WAYLAND_DISPLAY";
          ExecStartPre = [
            # startplasma fails while units of the previous desktop are still stopping
            ''-${pkgs.coreutils}/bin/timeout 30 ${lib.getExe pkgs.bash} -lc "while systemctl --user list-jobs --no-legend | grep -q ' stop '; do sleep 0.2; done"''
            "-${pkgs.systemd}/bin/busctl --user set-property org.a11y.Bus /org/a11y/bus org.a11y.Status IsEnabled b true"
          ];
          ExecStart = ''${lib.getExe pkgs.bash} -lc "exec startplasma-wayland"'';
          ExecStopPost = "-${pkgs.systemd}/bin/systemctl --user stop graphical-session.target plasma-workspace.target plasma-kwin_wayland.service";
        };
      };

      plasma-kwin_wayland = {
        overrideStrategy = "asDropin";
        environment.PATH = lib.mkForce null;

        serviceConfig = {
          # startplasma does not pass WAYLAND_DISPLAY on to the units
          EnvironmentFile = "/run/systemd-claude/desktop.env";
          ExecStart = [
            ""
            "${pkgs.kdePackages.kwin}/bin/kwin_wayland_wrapper --xwayland --no-lockscreen $KWIN_ARGUMENTS"
          ];
        };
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
