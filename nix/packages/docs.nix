{
  self,
  mdbook,
  nixosOptionsDoc,
  runCommand,
  stdenv,
}:
let
  host = self.inputs.nixpkgs.lib.nixosSystem {
    modules = [
      self.nixosModules.host
      { nixpkgs.hostPlatform = stdenv.hostPlatform.system; }
    ];
  };

  optionsDoc = nixosOptionsDoc {
    options.programs = { inherit (host.options.programs) systemd-claude; };
    transformOptions = option: option // { declarations = [ ]; };
  };
in
runCommand "systemd-claude-docs" { nativeBuildInputs = [ mdbook ]; } ''
  cp --recursive --no-preserve=mode ${../../docs} docs
  {
    echo "# NixOS options"
    echo
    echo "Options of the module \`nixosModules.host\`. See [Configuration](./configuration.md) for the same keys in a TOML file."
    echo
    cat ${optionsDoc.optionsCommonMark}
  } > docs/src/options.md
  mdbook build --dest-dir $out docs
''
