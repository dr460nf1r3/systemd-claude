self:
{ pkgs, ... }:
let
  foreignHello = pkgs.runCommand "foreign-hello" { nativeBuildInputs = [ pkgs.patchelf ]; } ''
    install -D ${pkgs.lib.getExe pkgs.hello} $out/bin/foreign-hello
    patchelf --set-interpreter /lib64/ld-linux-x86-64.so.2 --remove-rpath $out/bin/foreign-hello
  '';

  image = pkgs.dockerTools.buildImage {
    name = "test";
    tag = "latest";
    copyToRoot = pkgs.pkgsStatic.busybox;
    config.Cmd = [
      "/bin/ls"
      "/sys/class/net"
    ];
  };
in
{
  name = "systemd-claude";

  # Stands for the internet (203.0.113.0/24) and for a host in the LAN
  nodes.outside =
    { nodes, ... }:
    let
      lan = nodes.outside.networking.primaryIPAddress;
    in
    {
      networking = {
        firewall.enable = false;
        interfaces.eth1.ipv4.addresses = [
          {
            address = "203.0.113.10";
            prefixLength = 24;
          }
          {
            address = "203.0.113.11";
            prefixLength = 24;
          }
        ];
      };

      services.dnsmasq = {
        enable = true;
        settings = {
          no-resolv = true;
          address = [
            "/allowed.test/203.0.113.10"
            "/lan.allowed.test/${lan}"
            "/other.test/203.0.113.11"
          ];
        };
      };

      systemd.services.web = {
        wantedBy = [ "multi-user.target" ];
        script = "cd /etc && exec ${pkgs.python3.interpreter} -m http.server 80";
      };
    };

  nodes.host = { lib, nodes, ... }: {
    imports = [ self.nixosModules.host ];

    virtualisation = {
      memorySize = 6144;
      cores = 8;
      diskSize = 32768;
      emptyDiskImages = [ 32768 ];
      fileSystems."/var/lib/machines" = {
        device = "/dev/vdb";
        fsType = "btrfs";
        autoFormat = true;
      };
    };

    environment.systemPackages = [
      pkgs.file
      pkgs.wl-clipboard
      pkgs.kdePackages.kwin
    ];
    hardware.graphics.enable = true;

    # KWin needs a render device, vgem provides one that renders in software
    boot.kernelModules = [ "vgem" ];
    security.sudo.wheelNeedsPassword = false;
    nix.settings.fsync-metadata = false;

    users.users.alice = {
      isNormalUser = true;
      uid = 1000;
      extraGroups = [ "wheel" ];
      linger = true;
    };

    systemd.tmpfiles.rules = [
      "d /srv/share 0755 alice users -"
      "d /srv/docs 0755 alice users -"
      "d /srv/share/app 0755 alice users -"
      "f /srv/share/app/.env 0644 alice users - secret"
      "d /srv/share/app/.git 0755 alice users -"
      "d /srv/share/app/.git/hooks 0755 alice users -"
      "d /home/alice/.claude 0700 alice users -"
      "d /home/alice/.claude/skills 0700 alice users -"
      "f /home/alice/.claude/skills/page 0600 alice users - skill"
      "d /home/alice/.claude/projects 0700 alice users -"
      "f /home/alice/.claude/projects/host 0600 alice users - thread"
      "f /home/alice/.claude/CLAUDE.md 0600 alice users - instructions"
      "f /srv/docs/page 0644 alice users - text"
      "f /srv/share/existing 0644 alice users - old"
      "f /srv/share/foreign 0600 root root - secret"
    ];

    systemd.services.loopback = {
      wantedBy = [ "multi-user.target" ];
      script = "cd /etc && exec ${pkgs.python3.interpreter} -m http.server --bind 127.0.0.1 8123";
    };

    systemd.services.filtered = {
      wantedBy = [ "multi-user.target" ];
      script = "cd /etc && exec ${pkgs.python3.interpreter} -m http.server --bind 127.0.0.1 8125";
    };

    # Host service on all addresses, which the machine must not reach
    systemd.services.exposed = {
      wantedBy = [ "multi-user.target" ];
      script = "cd /etc && exec ${pkgs.python3.interpreter} -m http.server 8124";
    };

    networking = {
      firewall.allowedTCPPorts = [ 8124 ];
      useDHCP = lib.mkForce false;
      nameservers = [ nodes.outside.networking.primaryIPAddress ];
      interfaces.eth1.ipv4.routes = [
        {
          address = "203.0.113.0";
          prefixLength = 24;
          via = nodes.outside.networking.primaryIPAddress;
        }
      ];
    };

    programs.fish.enable = true;
    programs.systemd-claude = {
      enable = true;
      owner = "alice";
      defaultMachine = false;
      passwordless = true;

      machines.test = {
        modules = [
          {
            environment = {
              etc = {
                marker.text = "extended";
                "image.tar.gz".source = image;
              };
              systemPackages = [ foreignHello ];
            };
            virtualisation.docker.enable = true;
          }
        ];
        shares = [ "/srv/share" ];
        read_only_shares = [ "/srv/docs" ];
        hidden_files = [ ".env" ];
        read_only_files = [ ".git/hooks" ];
        audit_files = [ ".envrc" ];
        ports = [
          8123
          8125
        ];
        port_rules = [ "8125 GET /hostname" ];
        allow_domains = [ "allowed.test" ];
        block_domains = [ "blocked.allowed.test" ];
        render_node = "/dev/dri/renderD128";
        window_size = "1000x700";
        kvm = true;
        memory = "4G";
        cpus = 7;
        packages = [ "cowsay" ];
        setup = ''
          echo run >> ~/setup-runs
          test -e ~/setup-allowed
        '';
        claude_config = [
          "skills"
          "CLAUDE.md"
        ];
        claude_shares = [ "projects" ];
      };
    };
  };

  testScript = ''
    import shlex

    def alice(command):
        environment = "XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-host"
        return f"su - alice -c {shlex.quote(f'export {environment}; cd /srv/share; {command}')}"

    def guest(command):
        return alice(f"systemd-claude shell test bash -c {shlex.quote(command)}")

    def print_logs():
        print(host.execute("journalctl --machine=test --boot --no-pager _UID=1000 | tail -150")[1])
        print(host.execute("journalctl --boot --no-pager _UID=1000 | grep -v pam_unix | tail -40")[1])
        print(host.execute("coredumpctl info --no-pager kwin_wayland; coredumpctl --machine=test info --no-pager")[1])

    def wait_for_desktop():
        try:
            host.wait_until_succeeds(guest("pgrep -f '[p]lasmashell' && test -S $XDG_RUNTIME_DIR/wayland-1"), timeout=120)
        except Exception:
            print_logs()
            raise
        host.sleep(10)

    start_all()
    outside.wait_for_unit("dnsmasq.service")
    outside.wait_for_open_port(80)
    host.wait_for_unit("multi-user.target")
    host.wait_for_unit("user@1000.service")

    with subtest("nested compositor on the host"):
        host.succeed(alice("systemd-run --user --unit=host-kwin -E LIBGL_ALWAYS_SOFTWARE=1 "
            "kwin_wayland --virtual --no-lockscreen --socket wayland-host"))
        host.wait_for_file("/run/user/1000/wayland-host")

    with subtest("completion"):
        host.succeed("test -e /run/current-system/sw/share/fish/vendor_completions.d/systemd-claude.fish")
        assert "clipboard" in host.succeed(alice("fish -c 'complete --do-complete \"systemd-claude cli\"'"))
        host.succeed(alice("systemd-claude complete start t | grep '^test'"))

    with subtest("doctor"):
        output = host.succeed(alice("systemd-claude doctor"))
        assert "the compositor can show the desktop" in output, output

    with subtest("the first start installs the declared system"):
        host.succeed(alice("systemd-claude start test"))
        host.succeed(guest("true"))

    with subtest("modules extend the default guest"):
        host.succeed(guest("grep extended /etc/marker"))

    with subtest("shares"):
        host.succeed(guest("echo new >> existing && echo created > created"))
        assert host.succeed("stat -c %u:%g /srv/share/created").strip() == "1000:100"
        host.fail(guest("sudo cat foreign"))
        host.fail(guest("sudo chown root created"))
        host.succeed(guest("grep text /srv/docs/page"))
        host.fail(guest("echo new > /srv/docs/page"))
        host.fail(guest("sudo mount -o remount,bind,rw /srv/docs"))

    with subtest("protected files"):
        host.fail(guest("sudo grep secret app/.env"))
        host.fail(guest("touch app/.git/hooks/pre-commit"))
        host.fail(guest("rm -f app/.env"))
        host.succeed(guest("touch app/.git/config"))
        host.succeed("grep secret /srv/share/app/.env")

    with subtest("network"):
        host.succeed(guest("curl --fail --max-time 5 http://127.0.0.1:8123/hostname"))
        host.fail(guest("curl --fail --max-time 5 http://$(ip route show default | cut -d' ' -f3):8124/"))

    with subtest("port rules"):
        host.succeed(guest("curl --fail --max-time 5 http://127.0.0.1:8125/hostname"))
        host.fail(guest("curl --fail --max-time 5 http://127.0.0.1:8125/os-release"))

    with subtest("network filter"):
        def fetch(address):
            return guest(f"curl --fail --max-time 5 http://{address}/hostname")

        host.succeed(fetch("allowed.test"))
        host.succeed(fetch("www.allowed.test"))
        for refused in ("other.test", "203.0.113.11", "blocked.allowed.test", "lan.allowed.test"):
            host.fail(fetch(refused))
        blocked = host.succeed(alice("systemd-claude blocked test"))
        assert "other.test" in blocked and "blocked.allowed.test" in blocked, blocked
        assert "www.allowed.test" not in blocked, blocked
        # Same address as allowed.test, which runs an unfiltered name server
        host.fail(guest("timeout 5 bash -c 'echo > /dev/tcp/203.0.113.10/53'"))
        host.succeed("curl --fail --max-time 5 http://203.0.113.11/hostname")

    with subtest("prebuilt binaries run"):
        host.succeed(guest("foreign-hello"))

    with subtest("configuration of Claude Code"):
        host.succeed(guest("grep skill ~/.claude/skills/page && grep instructions ~/.claude/CLAUDE.md"))
        host.fail(guest("echo new > ~/.claude/CLAUDE.md"))
        host.succeed(guest("touch ~/.claude/own ~/.claude/skills/own"))
        host.succeed(guest("grep thread ~/.claude/projects/host && echo new > ~/.claude/projects/guest"))
        host.succeed("stat --format=%U /home/alice/.claude/projects/guest | grep -x alice")

    with subtest("limits"):
        limits = host.succeed("systemctl show systemd-nspawn@test --property=MemoryMax,CPUQuotaPerSecUSec")
        assert "MemoryMax=4294967296" in limits and "CPUQuotaPerSecUSec=7s" in limits, limits

    with subtest("KVM"):
        host.succeed(guest("test -r /dev/kvm -a -w /dev/kvm"))

    with subtest("Docker"):
        assert host.succeed(guest("sudo docker info --format '{{.Driver}}'")).strip() == "overlayfs"
        host.succeed(guest("sudo docker load --input /etc/image.tar.gz"))
        assert "eth0" in host.succeed(guest("sudo docker run --rm test"))

    with subtest("own Nix store"):
        host.succeed(guest("nix-store --add created"))

    with subtest("tools"):
        host.succeed(guest("claude --version"))
        host.succeed(alice("systemd-claude run test --version"))
        host.succeed(alice("systemd-claude run test --ephemeral --version"))
        host.succeed(alice("mkdir -p /srv/share/other"))
        audit = "systemd-claude run --wrapper 'echo run > app/.envrc; \"$@\"' test --version 2>&1"
        assert "new      /srv/share/app/.envrc" in host.succeed(alice(audit))
        assert ".envrc" not in host.succeed(alice(audit))
        only = "test -e /srv/share/app && ! test -e /srv/share/other && ! test -e /srv/docs/page && echo isolated"
        only = f"cd app && systemd-claude run --wrapper '{only}' test --project-only"
        assert "isolated" in host.succeed(alice(only))
        assert "wrapped" in host.succeed(alice("systemd-claude run --wrapper 'echo wrapped; \"$@\"' test --version"))
        host.fail("ls -d /var/lib/machines/tmp-* /var/lib/systemd-claude/tmp-*")
        assert host.succeed(alice("systemd-claude shell test echo '$HOME'")).strip() == "$HOME"
        host.succeed(guest("command -v agent-kwin"))
        # The server itself needs an account
        assert "--spawn" in host.succeed(alice("systemd-claude run test remote-control --help"))
        assert "must be logged in" in host.fail(alice("systemd-claude run test remote-control 2>&1"))
        host.succeed(guest("claude mcp list | grep agent-kwin"))

    with subtest("notifications"):
        # The run above has started the service. Nothing shows notifications in this VM
        host.succeed(alice("systemctl --user is-active systemd-claude-notify-test"))
        post = "curl --fail --silent --unix-socket /run/systemd-claude/notify.sock http://localhost/ --data-binary "
        host.succeed(guest(post + """'{"hook_event_name": "Stop"}'"""))
        host.fail(guest(post + "nonsense"))

    with subtest("leftover processes do not block the exit"):
        # systemd-run returns 1 if leftovers had to be killed, 124 is the timeout here
        status, _ = host.execute(guest("(trap \"\" TERM HUP; while :; do sleep 1; done) & sleep 1"), timeout=30)
        assert status != 124

    with subtest("the desktop runs without a window"):
        host.succeed(alice("systemd-claude desktop --headless test"))
        wait_for_desktop()
        host.succeed(alice("systemd-claude screenshot test headless.png"))
        host.succeed("file /srv/share/headless.png | grep 'PNG image data, 1000 x 700'")
        assert "nothing" in host.succeed(alice("systemd-claude status test"))
        host.copy_from_machine("/srv/share/headless.png")

    with subtest("the clipboard is copied on request"):
        host.succeed(alice("echo -n from-host | wl-copy --type 'text/plain;charset=utf-8' 2>/dev/null"))
        host.fail(guest("wl-paste | grep from-host"))
        host.succeed(alice("systemd-claude clipboard test push"))
        host.succeed(guest("wl-paste | grep from-host"))
        host.succeed(guest("systemd-run --user wl-copy --foreground from-guest && sleep 1"))
        host.succeed(alice("systemd-claude clipboard test pull"))
        host.succeed(alice("wl-paste | grep from-guest"))

    with subtest("Plasma runs in a window on the host"):
        host.succeed(alice("systemd-claude desktop test"))
        wait_for_desktop()
        host.succeed(guest("busctl --user call org.kde.KWin /KWin org.kde.KWin supportInformation >/dev/null"))

    with subtest("agent-kwin drives the desktop"):
        steps = [
            "session_connect",
            "app_launch command=konsole",
            "keyboard_type text='touch /srv/share/typed'",
            "keyboard_press keys=Return",
            "screen_capture",
        ]
        script = "; ".join(f"echo {shlex.quote(step)}; sleep 8" for step in steps)
        output = host.succeed(guest(f"{{ {script}; }} | agent-kwin repl 2>&1"))
        print(output)
        if ".png" not in output:
            print_logs()
            raise Exception("no screenshot")
        assert "Accessibility: on" in output
        host.succeed("test -e /srv/share/typed")

    with subtest("status and logs"):
        output = host.succeed(alice("systemd-claude status test"))
        assert "the desktop" in output and "/srv/docs" in output, output
        host.succeed(alice("systemd-claude logs test --lines=1"))

    with subtest("packages and setup script"):
        host.succeed(guest("cowsay hello && grep -c run ~/setup-runs | grep -x 1 && touch ~/setup-allowed"))

    with subtest("background jobs outlive the terminal"):
        trust = '{"hasCompletedOnboarding": true, "projects": {"/srv/share": {"hasTrustDialogAccepted": true}}}'
        host.succeed(guest(f"echo {shlex.quote(trust)} > ~/.claude.json"))
        # Claude Code repeats the request for minutes, as nothing listens there
        api = "--env ANTHROPIC_BASE_URL=http://127.0.0.1:9 --env ANTHROPIC_API_KEY=dummy"
        print(host.succeed(alice(f"systemd-claude run {api} test --bg hello 2>&1")))
        host.sleep(8)
        assert "in the background" in host.succeed(alice("systemd-claude status test"))
        host.execute(alice("timeout 8 script --quiet --command 'systemd-claude attach test' /dev/null"))
        host.sleep(8)
        assert "in the background" in host.succeed(alice("systemd-claude status test"))
        assert "no background job" in host.fail(alice("cd app && systemd-claude attach test 2>&1"))
        host.succeed(guest("claude daemon stop --any"))
        host.wait_until_fails(alice("systemd-claude status test | grep 'in the background'"), timeout=30)

    with subtest("a changed configuration waits for the desktop"):
        config = host.succeed("cat /etc/systemd-claude/test.toml").replace("cpus = 7", "cpus = 6")
        host.succeed(f"rm /etc/systemd-claude/test.toml && echo {shlex.quote(config)} > /etc/systemd-claude/test.toml")
        host.succeed("systemctl restart systemd-claude-refresh")
        assert "CPUQuotaPerSecUSec=7s" in host.succeed("systemctl show systemd-nspawn@test --property=CPUQuotaPerSecUSec")
        host.succeed("systemctl --machine=claude@test --user stop systemd-claude-desktop")
        host.wait_until_succeeds("systemctl restart systemd-claude-refresh && "
            "systemctl show systemd-nspawn@test --property=CPUQuotaPerSecUSec | grep 6s", timeout=90)
        host.succeed("systemd-claude start test")
        host.succeed(guest("grep -c run ~/setup-runs | grep -x 2"))

    with subtest("without a password for sudo"):
        real = host.succeed("readlink -f /etc/sudoers").strip()
        host.succeed(f"grep -v '^%wheel.*NOPASSWD' {real} > /run/sudoers && chmod 440 /run/sudoers")
        host.succeed("echo '%wheel ALL=(ALL:ALL) SETENV: ALL' > /run/wheel && cat /run/wheel /run/sudoers > /run/strict && chmod 440 /run/strict")
        host.succeed(f"mount --bind /run/strict {real}")
        host.fail(alice("sudo -n true"))
        host.succeed(alice("systemd-claude stop test && systemd-claude start test"))
        host.succeed(guest("true\ntrue"))
        host.succeed(alice("systemd-claude run test --version"))
        host.succeed(alice("systemd-claude status test"))

        program = host.succeed("readlink -f /run/current-system/sw/bin/systemd-claude").strip()
        for refused in (
            "hook configure test",
            "hook remove test",
            "start other",
            "start test --help",
        ):
            assert "password is required" in host.fail(alice(f"sudo -n {program} {refused} 2>&1 </dev/null"))
        assert "not allowed to set" in host.fail(alice(f"sudo -n PYTHONPATH=/tmp {program} start test 2>&1"))
        assert "password is required" in host.fail(alice("sudo -n systemd-run --machine=claude@test --user true 2>&1"))

        host.succeed(alice("systemd-claude stop test"))
        host.succeed("install -D -m 755 /dev/stdin /srv/fake/systemctl <<< $'#!/bin/sh\ntouch /srv/fake/used\nexit 1'")
        host.succeed("chown -R alice /srv/fake")
        host.succeed(alice(f"PATH=/srv/fake:$PATH sudo -n {program} start test"))
        host.fail("test -e /srv/fake/used")

        runtime = "/run/systemd-claude/test"
        host.fail(alice(f"mv {runtime}/exchange {runtime}/moved"))
        host.fail(alice(f"ln -s /etc {runtime}/link"))
        host.fail(f"su - nobody -s /bin/sh -c 'ls {runtime}/exchange'")

        host.succeed("install -d -m 700 /srv/private && install -d /srv/private/open && echo secret > /srv/private/open/file")
        host.succeed(alice("systemd-claude stop test"))
        projects = "/home/alice/.claude/projects"
        host.succeed(f"mv {projects} {projects}.old && ln -s /srv/private/open {projects}")
        host.fail(alice("systemd-claude start test"))
        host.succeed(f"rm {projects} && mv {projects}.old {projects}")
        host.succeed("systemctl reset-failed systemd-nspawn@test || true")
        host.succeed(alice("systemd-claude start test"))
        host.succeed(f"umount {real}")

    with subtest("stop cleans up"):
        host.succeed(alice("systemd-claude stop test"))
        host.fail("mountpoint -q /run/systemd-claude/test/shares/0")
        host.fail("iptables -S | grep ve-test")

    with subtest("an update does not follow links to the host"):
        profiles = "/var/lib/machines/test/nix/var/nix/profiles"
        system = host.succeed(f"readlink {profiles}/$(readlink {profiles}/system)").strip()
        host.succeed(f"mkdir /srv/trap && mv {profiles} {profiles}.old && ln -s /srv/trap {profiles}")
        host.fail(f"systemd-claude hook update test {system}")
        assert host.succeed("ls -A /srv/trap") == ""
        host.succeed(f"rm {profiles} && mv {profiles}.old {profiles}")
        host.succeed(f"systemd-claude hook update test {system}")

    with subtest("snapshots"):
        nested = "/var/lib/machines/test/home/claude/nested"
        host.succeed(f"btrfs subvolume create {nested} && echo old > {nested}/file")
        host.succeed(alice("systemd-claude snapshot test before"))
        host.succeed(f"echo new > {nested}/file")
        host.succeed(alice("systemd-claude restore --yes test before"))
        assert host.succeed(f"cat {nested}/file").strip() == "old"
        assert "before" in host.succeed(alice("systemd-claude snapshots test"))
        host.succeed("systemd-claude hook snapshot-update test")
        host.succeed(alice("systemd-claude clone test copy --snapshot before"))
        host.succeed(alice("systemd-claude start copy"))
        host.succeed(alice("systemd-claude shell copy cat /home/claude/nested/file"))
        host.succeed("sed -i 's/^ephemeral = false/ephemeral = true/' /var/lib/systemd-claude/copy.toml")
        host.succeed(alice("systemd-claude shell copy true"))
        host.succeed(alice("systemd-claude shell copy touch /home/claude/lost"))
        host.succeed(alice("systemd-claude stop copy && systemd-claude start copy"))
        host.fail(alice("systemd-claude shell copy test -e /home/claude/lost"))
        host.succeed(alice("systemd-claude remove --yes copy"))
        host.succeed(alice("systemd-claude remove-snapshot --yes test before"))
        host.fail("test -e /var/lib/machines/test@before")

        host.succeed(alice("systemd-claude start test"))
        host.fail(alice("systemd-claude snapshot test running"))
        host.succeed(guest("docker --version"))

    with subtest("remove deletes everything except the shares"):
        host.fail("test -e /var/lib/machines/test/nix/var/nix/profiles/system-2-link")
        host.succeed(alice("systemd-claude remove --yes test"))
        host.fail("ls -d /var/lib/machines/test*")
        host.succeed("test -e /srv/share/created")
  '';
}
