{
  lib,
  python3Packages,
  fetchFromGitHub,
  gobject-introspection,
  wrapGAppsNoGuiHook,
  at-spi2-core,
  dbus,
  kdePackages,
  libei,
  wayland-utils,
  wl-clipboard,
  wtype,
}:
python3Packages.buildPythonApplication rec {
  pname = "kwin-mcp";
  version = "1.0.0-unstable-2026-12-24";
  pyproject = true;

  src = fetchFromGitHub {
    owner = "isac322";
    repo = "kwin-mcp";
    rev = "68a4aad47380331e3c355ec080f9182123730c41";
    hash = "sha256-kyY72AYB2xjrbcD8lC4OXUAR/KQDWlTodTOGZMTxfAI=";
  };

  postPatch = ''
    substituteInPlace src/kwin_mcp/input.py \
      --replace-fail 'CDLL("libei.so.1")' 'CDLL("${lib.getLib libei}/lib/libei.so.1")'
    substituteInPlace src/kwin_mcp/{core,input,session,screenshot}.py \
      --replace-fail sys.executable '"${placeholder "out"}/libexec/python"'
  '';

  build-system = [ python3Packages.uv-build ];

  nativeBuildInputs = [
    gobject-introspection
    wrapGAppsNoGuiHook
  ];

  buildInputs = [ at-spi2-core ];

  dependencies = with python3Packages; [
    dbus-python
    mcp
    pillow
    pygobject3
  ];

  # The bare interpreter does not find kwin_mcp, so the helper processes need PYTHONPATH
  postInstall = ''
    makeWrapper ${python3Packages.python.interpreter} $out/libexec/python \
      --prefix PYTHONPATH : "$out/${python3Packages.python.sitePackages}:${python3Packages.makePythonPath dependencies}"
  '';

  dontWrapGApps = true;

  preFixup = ''
    makeWrapperArgs+=("''${gappsWrapperArgs[@]}")
  '';

  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath [
      dbus
      kdePackages.spectacle
      wayland-utils
      wl-clipboard
      wtype
    ])
  ];

  pythonImportsCheck = [ "kwin_mcp.server" ];

  meta = {
    description = "MCP server for GUI automation on KDE Plasma 6 Wayland";
    homepage = "https://github.com/isac322/kwin-mcp";
    license = lib.licenses.mit;
    mainProgram = "kwin-mcp";
    platforms = lib.platforms.linux;
  };
}
