{
  lib,
  installShellFiles,
  python3Packages,
  acl,
  btrfs-progs,
  wl-clipboard,
  coreutils,
  dnsmasq,
  gnutar,
  iproute2,
  ipset,
  iptables,
  util-linux,
}:
python3Packages.buildPythonApplication {
  pname = "systemd-claude";
  version = "1.2.0";
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../..;
    fileset = lib.fileset.unions [
      ../../LICENSE
      ../../README.md
      ../../pyproject.toml
      ../../src
      ../../tests/unit
    ];
  };

  build-system = [ python3Packages.uv-build ];

  nativeBuildInputs = [ installShellFiles ];

  # systemd, sudo and nix come from the host, because they must match its running daemons
  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath [
      acl
      btrfs-progs
      wl-clipboard
      coreutils
      dnsmasq
      gnutar
      iproute2
      ipset
      iptables
      util-linux
    ])
  ];

  postInstall = ''
    installShellCompletion --cmd systemd-claude src/systemd_claude/data/completion.{bash,fish,zsh}
  '';

  nativeCheckInputs = with python3Packages; [
    pytest-cov-stub
    pytestCheckHook
  ];

  pythonImportsCheck = [ "systemd_claude.cli" ];

  meta = {
    description = "systemd-nspawn machines with a KDE Plasma desktop for Claude Code";
    license = lib.licenses.gpl3Plus;
    mainProgram = "systemd-claude";
    platforms = lib.platforms.linux;
  };
}
