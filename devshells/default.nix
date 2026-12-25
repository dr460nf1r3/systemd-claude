{
  self,
  forAllSystems,
  checks,
}:
forAllSystems (
  pkgs:
  let
    inherit (pkgs.stdenv.hostPlatform) system;
    inherit (checks.${system}.pre-commit) shellHook enabledPackages;
  in
  {
    default = pkgs.mkShell {
      shellHook = ''
        ${shellHook}
        export UV_PYTHON=${pkgs.python3.interpreter} UV_PYTHON_DOWNLOADS=never
      '';

      packages = enabledPackages ++ [
        self.formatter.${system}
        pkgs.uv
      ];
    };
  }
)
