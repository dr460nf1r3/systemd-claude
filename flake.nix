{
  description = "systemd-nspawn machines with a KDE Plasma desktop for Claude Code";

  nixConfig = {
    extra-substituters = [ "https://cache.numtide.com" ];
    extra-trusted-public-keys = [
      "niks3.numtide.com-1:DTx8wZduET09hRmMtKdQDxNNthLQETkc/yaX7M4qK0g="
    ];
  };

  inputs = {
    nixpkgs.url = "https://channels.nixos.org/nixos-unstable/nixexprs.tar.zst";

    llm-agents = {
      url = "github:numtide/llm-agents.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    treefmt-nix = {
      url = "github:numtide/treefmt-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    git-hooks = {
      url = "github:cachix/git-hooks.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      self,
      nixpkgs,
      llm-agents,
      ...
    }@inputs:
    let
      inherit (nixpkgs) lib;

      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];

      forAllSystems = f: lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});

      mkPreCommitCheck =
        pkgs:
        inputs.git-hooks.lib.${pkgs.stdenv.hostPlatform.system}.run {
          src = ./.;
          package = pkgs.prek;
          hooks = {
            convco.enable = true;
            treefmt = {
              enable = true;
              package = self.formatter.${pkgs.stdenv.hostPlatform.system};
            };
            detect-secrets = {
              enable = true;
              entry = "${pkgs.detect-secrets}/bin/detect-secrets-hook --exclude-lines '(rev|hash|KWIN_MCP_REVISION) = '";
              excludes = [ "\\.lock$" ];
            };
            ty = {
              enable = true;
              entry = "${lib.getExe pkgs.ty} check --python ${pkgs.python3.withPackages (ps: [ ps.pytest ])}";
            };
          };
        };
    in
    {
      packages = forAllSystems (pkgs: rec {
        default = systemd-claude;
        docs = pkgs.callPackage ./nix/packages/docs.nix { inherit self; };
        kwin-mcp = pkgs.callPackage ./nix/packages/kwin-mcp.nix { };
        systemd-claude = pkgs.callPackage ./nix/packages/systemd-claude.nix { };
      });

      nixosModules = {
        host = import ./nix/modules/host.nix self;
        guest = import ./nix/modules/guest.nix { inherit self llm-agents; };
      };

      nixosConfigurations = lib.listToAttrs (
        map (
          system:
          lib.nameValuePair "claude-${lib.removeSuffix "-linux" system}" (
            lib.nixosSystem {
              inherit system;
              modules = [
                self.nixosModules.guest
                { system.stateVersion = "26.11"; }
              ];
            }
          )
        ) systems
      );

      checks = forAllSystems (
        pkgs:
        {
          pre-commit = mkPreCommitCheck pkgs;
          inherit (self.packages.${pkgs.stdenv.hostPlatform.system}) docs kwin-mcp systemd-claude;
        }
        // lib.optionalAttrs pkgs.stdenv.hostPlatform.isx86_64 {
          machine = pkgs.testers.runNixOSTest (import ./tests/machine.nix self);
        }
      );

      devShells = import ./devshells {
        inherit self forAllSystems;
        inherit (self) checks;
      };

      formatter = forAllSystems (
        pkgs:
        import ./devshells/formatter.nix {
          inherit pkgs;
          inherit (inputs) treefmt-nix;
        }
      );
    };
}
