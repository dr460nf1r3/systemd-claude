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
  pname = "agent-kwin";
  version = "1.0.3";

  src = fetchFromGitHub {
    owner = "isac322";
    repo = "agent-kwin";
    tag = "v${finalAttrs.version}";
    hash = "sha256-31L4FWblxd4C/MzKaefKJJSuKL7gkMTwDNREVx0NVxc=";
  };

  sourceRoot = "${finalAttrs.src.name}/crates/agent-kwin";

  cargoHash = "sha256-at/9gU8XM0is35WbXT16w+9wQaz6Mh8/5B2DLuoxGKE=";

  # The tests start dbus-daemon with /etc/dbus-1/session.conf, which the sandbox does not have
  postPatch = ''
    substituteInPlace src/bus.rs \
      --replace-fail '"--session"' '"--config-file=${dbus}/share/dbus-1/session.conf"'
  '';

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
    homepage = "https://github.com/isac322/agent-kwin";
    license = lib.licenses.mit;
    mainProgram = "agent-kwin";
    platforms = lib.platforms.linux;
  };
})
