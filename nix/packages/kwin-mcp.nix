{
  lib,
  rustPlatform,
  fetchFromGitHub,
  makeWrapper,
  versionCheckHook,
  dbus,
  kdePackages,
  libxkbcommon,
}:
rustPlatform.buildRustPackage (finalAttrs: {
  pname = "kwin-mcp";
  version = "1.0.1";

  src = fetchFromGitHub {
    owner = "isac322";
    repo = "kwin-mcp";
    tag = "v${finalAttrs.version}";
    hash = "sha256-5wi53RemW2t1RjUvCkRarT3PLey13NGKa3p+qzG7/Jc=";
  };

  sourceRoot = "${finalAttrs.src.name}/crates/agent-kwin";

  cargoHash = "sha256-/cKGVdAxfFOVmHRXnUoSvyzXWPP7NWIMJMfWcHv3VIE=";

  # The tests start dbus-daemon with /etc/dbus-1/session.conf, which the sandbox does not have
  postPatch = ''
    substituteInPlace src/bus.rs \
      --replace-fail '"--session"' '"--config-file=${dbus}/share/dbus-1/session.conf"'
  '';

  buildFeatures = [ "kwin-mcp-package" ];

  nativeBuildInputs = [ makeWrapper ];

  nativeCheckInputs = [ dbus ];

  preCheck = ''
    export LD_LIBRARY_PATH=${lib.makeLibraryPath [ libxkbcommon ]}
  '';

  postFixup = ''
    patchelf --add-rpath ${lib.makeLibraryPath [ libxkbcommon ]} $out/bin/agent-kwin
    wrapProgram $out/bin/agent-kwin --prefix PATH : ${
      lib.makeBinPath [
        dbus
        kdePackages.spectacle
      ]
    }
  '';

  nativeInstallCheckInputs = [ versionCheckHook ];
  versionCheckProgram = "${placeholder "out"}/bin/agent-kwin";
  doInstallCheck = true;

  meta = {
    description = "MCP server for GUI automation on KDE Plasma 6 Wayland";
    homepage = "https://github.com/isac322/kwin-mcp";
    license = lib.licenses.mit;
    mainProgram = "kwin-mcp";
    platforms = lib.platforms.linux;
  };
})
