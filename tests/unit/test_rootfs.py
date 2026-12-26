import pytest

from systemd_claude import rootfs, untrusted
from systemd_claude.config import DISTRO_NAMES, Error, Machine
from systemd_claude.distros import DISTROS, get_distro
from systemd_claude.distros.garuda import Garuda
from systemd_claude.distros.nixos import SYSTEM_PROFILE, NixOS


def make_machine(image, distro="garuda") -> Machine:
    return Machine(name="test", distro=distro, image=str(image), owner="alice")


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "image"
    (path / "usr").mkdir(parents=True)
    return path


def test_every_distro_has_an_adapter():
    assert set(DISTROS) == set(DISTRO_NAMES)


def test_build_uses_the_flake_attribute(commands):
    commands.outputs["nix"] = "/nix/store/system\n"
    system = get_distro(make_machine("/infra#claude", "nixos")).build_image()
    assert system == "/nix/store/system"
    assert commands.calls[0][-1].startswith("/infra#nixosConfigurations.claude.config")


def test_build_keeps_store_paths(commands):
    assert get_distro(make_machine("/nix/store/x", "nixos")).build_image() == "/nix/store/x"
    assert commands.calls == []


def test_build_rejects_images_without_attribute():
    with pytest.raises(Error, match="must be"):
        get_distro(make_machine("/infra", "nixos")).build_image()


@pytest.fixture
def system(monkeypatch, tmp_path):
    monkeypatch.setattr(untrusted.shutil, "which", lambda name: f"/bin/{name}")
    path = tmp_path / "system"
    (path / "etc").mkdir(parents=True)
    (path / "etc/os-release").write_text("ID=nixos\n")
    return path


def test_nixos_root_boots_the_system_profile(host, commands, system):
    commands.failing.append("btrfs")
    target = make_machine(system, "nixos")

    rootfs.create(target)

    assert str((target.root / "sbin/init").readlink()) == "/nix/var/nix/profiles/system/init"
    assert (target.root / "etc/os-release").read_text() == "ID=nixos\n"


def test_update_does_not_follow_links_to_the_host(host, commands, system):
    outside = host / "outside"
    outside.mkdir()
    (outside / "init").write_text("host")
    target = make_machine(system, "nixos")
    target.root.mkdir()
    (target.root / "sbin").symlink_to(outside)

    with pytest.raises(Error, match="link"):
        NixOS(target).install()
    assert (outside / "init").read_text() == "host"


def test_nix_can_only_write_to_the_root(host, commands, system):
    target = make_machine(system, "nixos")
    target.root.mkdir()
    NixOS(target).install()
    nix = [line for line in commands.lines() if "/bin/nix" in line]
    assert len(nix) == 2
    assert all(f"ProtectSystem=strict --property=ReadWritePaths={target.root} " in x for x in nix)


def test_reset_identity_does_not_follow_links_to_the_host(tmp_path):
    outside, root = tmp_path / "outside", tmp_path / "root"
    for directory in (outside, root):
        directory.mkdir()
    (outside / "machine-id").write_text("host")
    (root / "etc").symlink_to(outside)

    with pytest.raises(Error, match="link"):
        rootfs.reset_identity(root)
    assert (outside / "machine-id").read_text() == "host"


def test_garuda_is_provisioned(host, commands, image, monkeypatch):
    commands.failing.append("btrfs")
    target = make_machine(image)

    def unpack(_distro):
        (target.root / "etc").mkdir()
        (target.root / "etc/pacman.conf").write_text("[options]\nColor\n")

    monkeypatch.setattr(Garuda, "_unpack", unpack)

    rootfs.create(target)

    root = target.root
    assert "NOPASSWD" in (root / "etc/sudoers.d/50-systemd-claude").read_text()
    assert (root / "etc/resolv.conf").is_symlink()
    hooks = root / "etc/systemd-claude/pacman-hooks"
    assert str((hooks / "90-dracut-install.hook").readlink()) == "/dev/null"
    assert (root / "etc/pacman.conf").read_text().splitlines() == [
        "[options]",
        "HookDir = /etc/pacman.d/hooks/",
        "HookDir = /etc/systemd-claude/pacman-hooks/",
        "Color",
    ]
    inside = [line for line in commands.lines() if line.startswith("systemd-nspawn")]
    assert all(f"--private-users={target.uid_base}:65536" in line for line in inside)


def test_failed_create_leaves_no_root(host, commands, image):
    commands.failing += ["btrfs", "machinectl"]
    target = make_machine(image)
    with pytest.raises(Error, match="os-release"):
        rootfs.create(target)
    assert not target.root.exists()


def test_create_refuses_an_existing_root(host, commands, image):
    target = make_machine(image)
    target.root.mkdir()
    with pytest.raises(Error, match="already exists"):
        rootfs.create(target)
    assert target.root.exists()


def test_unpack_rejects_other_files(tmp_path):
    with pytest.raises(Error, match="neither"):
        Garuda(make_machine(tmp_path / "missing"))._unpack()


def test_declared_system_is_installed_once(host, commands, monkeypatch):
    installed = []

    def install(distro):
        system = distro.machine.image
        installed.append(system)
        profiles = (distro.machine.root / SYSTEM_PROFILE).parent
        profiles.mkdir(parents=True, exist_ok=True)
        generation = profiles / f"system-{len(installed)}-link"
        generation.symlink_to(system)
        (profiles / "system").unlink(missing_ok=True)
        (profiles / "system").symlink_to(generation.name)

    commands.failing.append("btrfs")
    monkeypatch.setattr(NixOS, "install", install)
    for image in ("/nix/store/one", "/nix/store/one", "/nix/store/two"):
        rootfs.sync_declared(make_machine(image, "nixos"))

    assert installed == ["/nix/store/one", "/nix/store/two"]


def test_flake_images_are_not_installed_on_start(host, commands):
    rootfs.sync_declared(make_machine("/infra#claude", "nixos"))
    assert commands.calls == []
