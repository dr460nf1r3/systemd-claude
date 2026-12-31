self:
{
  config,
  lib,
  pkgs,
  ...
}:
let
  inherit (lib) mkOption types;
  inherit (pkgs.stdenv.hostPlatform) system;

  cfg = config.programs.systemd-claude;
  toml = pkgs.formats.toml { };

  defaultGuest = self.nixosConfigurations."claude-${lib.removeSuffix "-linux" system}";

  listOption =
    type: description:
    mkOption {
      type = types.listOf type;
      default = [ ];
      inherit description;
    };

  machine = types.submodule (
    { config, ... }:
    {
      options = {
        distro = mkOption {
          type = types.enum [
            "nixos"
            "garuda"
          ];
          default = "nixos";
          description = "Distribution of the machine.";
        };

        image = mkOption {
          type = types.str;
          default = "${(defaultGuest.extendModules {
            modules = [
              (
                { pkgs, ... }:
                {
                  systemd-claude.user = config.guest_user;
                  environment.systemPackages = map (
                    name:
                    lib.attrByPath (lib.splitString "." name) (throw "systemd-claude: no package ${name} in nixpkgs")
                      pkgs
                  ) config.packages;
                }
              )
            ]
            ++ config.modules;
          }).config.system.build.toplevel
          }";
          defaultText = "the NixOS configuration of this flake, extended with `modules`";
          example = "/data/Projects/infra#claude";
          description = ''
            Store path of a NixOS system, installed when the machine is started.
            Or `<flake>#<nixosConfiguration>`, a root directory or a tar archive,
            which need `systemd-claude create <name>`.
          '';
        };

        modules = mkOption {
          type = types.listOf types.deferredModule;
          default = [ ];
          description = "NixOS modules added to the default `image`.";
        };

        owner = mkOption {
          type = types.str;
          default = cfg.owner;
          defaultText = lib.literalExpression "config.programs.systemd-claude.owner";
          description = "Host user who runs the machine. Shares are written with this user's UID.";
        };

        guest_user = mkOption {
          type = types.str;
          default = "claude";
          description = "User in the machine, must match `systemd-claude.user` of a custom `image`.";
        };

        shares = listOption types.str "Host directories, writable in the machine at the same path.";

        read_only_shares = listOption types.str ''
          Host directories, readable in the machine at the same path, but not writable.
        '';

        hidden_files = listOption types.str ''
          Names or patterns of files and directories in the shares that the machine cannot read,
          for example `.env`. Only those that exist when the machine starts are covered.
        '';

        read_only_files = listOption types.str ''
          Names or patterns of files and directories in the shares that the machine cannot change,
          for example `.git/hooks`. Only those that exist when the machine starts are covered.
        '';

        audit_files = listOption types.str ''
          Names or patterns of files and directories in the writable shares, for example `.git/hooks`.
          `systemd-claude run` lists those that have changed when Claude Code exits.
        '';

        share_gids = listOption types.int ''
          Further host group IDs whose files in the shares are writable.
          The owner's primary group and the group with the owner's UID always are.
        '';

        ports = listOption types.port "TCP ports of the host's loopback, forwarded into the machine.";

        port_rules = mkOption {
          type = types.listOf types.str;
          default = [ ];
          example = [
            "8080 GET /docs/*"
            "8080 POST /mcp search read_*"
          ];
          description = ''
            HTTP requests that the services behind `ports` accept from the machine, as port, method
            and path. Names after the path limit an MCP server to these tools. A port without a rule
            is not filtered.
          '';
        };

        allow_domains = listOption types.str ''
          If not empty, the machine only reaches these domains, their subdomains and `allow_networks`.
        '';

        block_domains = listOption types.str ''
          Domains that do not resolve in the machine, including their subdomains.
        '';

        allow_networks = listOption types.str ''
          IPv4 addresses and networks that are always reachable, also inside `block_networks`.
        '';

        block_networks = mkOption {
          type = types.listOf types.str;
          default = [
            "10.0.0.0/8"
            "100.64.0.0/10"
            "169.254.0.0/16"
            "172.16.0.0/12"
            "192.168.0.0/16"
          ];
          description = "IPv4 networks that are not reachable. By default all private networks.";
        };

        render_node = mkOption {
          type = types.str;
          default = "auto";
          example = "/dev/dri/renderD128";
          description = "`auto` for the first AMD or Intel GPU, `nvidia`, `none`, or a device path. The desktop needs one.";
        };

        window_size = mkOption {
          type = types.strMatching "[1-9][0-9]{2,4}x[1-9][0-9]{2,4}";
          default = "1600x900";
          description = "Width and height of the desktop in pixels.";
        };

        window_scale = mkOption {
          type = types.numbers.between 0.5 4;
          default = 1.0;
          description = "Scaling of the desktop.";
        };

        kvm = mkOption {
          type = types.bool;
          default = false;
          description = "Whether the machine can use KVM of the host (`/dev/kvm`), for example for QEMU.";
        };

        ephemeral = mkOption {
          type = types.bool;
          default = false;
          description = ''
            Whether all changes outside of the shares are lost when the machine stops,
            including the login of Claude Code if it is newer than this setting.
          '';
        };

        project_only = mkOption {
          type = types.bool;
          default = false;
          description = ''
            Whether `systemd-claude run` always uses a temporary copy of the machine that shares
            only the current project. This is the Git repository, or the current directory outside
            of one.
          '';
        };

        memory = mkOption {
          type = types.str;
          default = "";
          example = "16G";
          description = "Limit of RAM, as a size or a percentage of the host's RAM. Empty for none.";
        };

        cpus = mkOption {
          type = types.ints.unsigned;
          default = 0;
          description = "Limit of CPU time in cores. 0 for none.";
        };

        tasks = mkOption {
          type = types.ints.unsigned;
          default = 0;
          description = "Limit of processes and threads. 0 for the default of systemd-nspawn.";
        };

        notifications = mkOption {
          type = types.bool;
          default = true;
          description = "Whether the host shows a notification when Claude Code finishes or asks.";
        };

        claude_args = listOption types.str "Arguments that `systemd-claude run` always passes to claude.";

        claude_config = mkOption {
          type = types.listOf types.str;
          default = [ ];
          example = [
            "skills"
            "CLAUDE.md"
          ];
          description = ''
            Entries of the owner's `~/.claude` that the machine sees read-only. Machines that do
            not run NixOS also see the host's `/nix/store`, because Home Manager links into it.
          '';
        };

        claude_shares = mkOption {
          type = types.listOf types.str;
          default = [ ];
          example = [ "projects" ];
          description = ''
            Directories in the owner's `~/.claude` that the machine can write. They appear in
            `~/.claude` of `guest_user`. With `projects`, the host and the machine share the
            transcripts and the auto-memory of Claude Code.
          '';
        };

        packages = mkOption {
          type = types.listOf types.str;
          default = [ ];
          example = [
            "rustup"
            "nodejs"
          ];
          description = ''
            Names of packages to install, from nixpkgs or from the repositories of Garuda Linux.
            They are added to the default `image`. If `image` is the store path of another NixOS
            system, add them to its configuration instead.
          '';
        };

        setup = mkOption {
          type = types.lines;
          default = "";
          example = "rustup default stable";
          description = ''
            Bash script that `guest_user` runs in the machine after the first start, and again after
            the script has changed. It stops at the first command that fails, and is then repeated at
            the next start.
          '';
        };

        prompt = mkOption {
          type = types.lines;
          default = "";
          example = "Run the tests before you finish.";
          description = ''
            Instructions that are added to the system prompt of Claude Code, after a description
            of the machine. `systemd-claude prompt <name>` prints the complete text.
          '';
        };
      };
    }
  );
in
{
  options.programs.systemd-claude = {
    enable = lib.mkEnableOption "systemd-claude";

    package = mkOption {
      type = types.package;
      default = self.packages.${system}.systemd-claude;
      defaultText = lib.literalExpression "systemd-claude.packages.\${system}.systemd-claude";
      description = "systemd-claude package to use.";
    };

    owner = mkOption {
      type = types.str;
      example = "alice";
      description = "Default `owner` of the machines.";
    };

    passwordless = mkOption {
      type = types.bool;
      default = false;
      description = ''
        Whether the owners of the declared machines can start, stop and use them without the
        password for sudo. Other commands, such as `create`, `remove` and `logs`, still ask for it.
      '';
    };

    defaultMachine = mkOption {
      type = types.bool;
      default = true;
      description = "Whether to declare the machine `claude`. Adjust it in `machines.claude`.";
    };

    machines = mkOption {
      type = types.attrsOf machine;
      default = { };
      description = "Machines by name.";
    };
  };

  config = lib.mkIf cfg.enable {
    programs.systemd-claude.machines = lib.mkIf cfg.defaultMachine { claude = { }; };

    # Restarts running machines with a changed configuration, unless something is active in them
    systemd.services.systemd-claude-refresh = lib.mkIf (cfg.machines != { }) {
      description = "Apply changed configurations of Claude Code machines";
      wantedBy = [ "multi-user.target" ];
      restartTriggers = map (name: config.environment.etc."systemd-claude/${name}.toml".source) (
        lib.attrNames cfg.machines
      );
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = map (name: "${lib.getExe cfg.package} hook refresh ${name}") (
          lib.attrNames cfg.machines
        );
      };
    };

    security.sudo = lib.mkIf cfg.passwordless {
      extraRules = lib.mapAttrsToList (
        name: value:
        let
          program = lib.getExe cfg.package;
          # sudo does not match the store path when it is called through this one
          systemctl = "/run/current-system/sw/bin/systemctl --machine\\=${value.guest_user}@${name} --user";
          desktop = "systemd-claude-desktop.service";
        in
        {
          users = [ value.owner ];
          commands =
            map
              (command: {
                inherit command;
                options = [ "NOPASSWD" ];
              })
              [
                "${program} start ${name}"
                "${program} stop ${name}"
                "${program} hook refresh ${name}"
                "${program} hook status ${name}"
                "${program} hook session ${name} *"
                "${systemctl} is-active --quiet ${desktop}"
                "${systemctl} start ${desktop}"
                "${systemctl} stop ${desktop}"
              ];
        }
      ) cfg.machines;

      # Otherwise root would run programs from the PATH of the caller
      extraConfig = ''
        Defaults!${lib.getExe cfg.package} secure_path="/run/wrappers/bin:/run/current-system/sw/bin"
      '';
    };

    environment = {
      systemPackages = [ cfg.package ];

      etc = lib.mapAttrs' (
        name: value:
        lib.nameValuePair "systemd-claude/${name}.toml" {
          source = toml.generate "${name}.toml" (removeAttrs value [ "modules" ]);
        }
      ) cfg.machines;
    };
  };
}
