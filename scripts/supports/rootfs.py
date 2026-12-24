from __future__ import annotations

import os
import platform
import re
import shutil
from pathlib import Path
from typing import Any

from .common import *
from .config import (
    client_ssh_key,
    read_package_list,
    shares_for_vm,
    shared_host_key,
    stable_mac,
)
from .constants import *
from .translation import m, t


def check_subvolume(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        fail(m(10200, path))
    command(["btrfs", "subvolume", "show", str(path)], capture=True)


def delete_subvolume(path: Path) -> None:
    check_subvolume(path)
    if has_mounts_below(path):
        fail(m(10201, path))
    command(["btrfs", "subvolume", "delete", str(path)])


def unmount_targets(targets: list[Path]) -> None:
    errors = []
    for target in reversed(targets):
        for mount_target in mount_targets_below(target):
            result = command(["umount", mount_target], capture=True, check=False)
            if result.returncode:
                errors.append(f"{mount_target}: {result.stderr.strip()}")
    if errors:
        fail(m(10202, '; '.join(errors)))


def mount_chroot_filesystems(root: Path) -> list[Path]:
    mounted: list[Path] = []
    try:
        for source in ("/dev", "/proc", "/sys"):
            target = root.joinpath(source.lstrip("/"))
            target.mkdir(mode=0o755, parents=True, exist_ok=True)
            command(["mount", "--rbind", source, str(target)])
            mounted.append(target)
            command(["mount", "--make-rslave", str(target)])
    except Exception:
        unmount_targets(mounted)
        raise
    return mounted


def install_packages(root: Path, fedora_release: str, packages: list[str]) -> None:
    cache = Path("/var/cache/libdnf5")
    if not cache.is_dir():
        fail(m(10203, cache))
    config = root.joinpath("etc/dnf/dnf.conf")
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(f"""[main]
gpgcheck=1
install_weak_deps=False
installonly_limit=3
clean_requirements_on_remove=True
keepcache=True
exit_on_lock=True
ip_resolve=4
max_parallel_downloads=10
fastestmirror=True
best=False
cachedir={cache}
""")
    base = [
        "dnf5",
        f"--installroot={root}",
        f"--config={config}",
        f"--setopt=cachedir={cache}",
        "-y",
    ]
    progress(m(10072))
    mounted = mount_chroot_filesystems(root)
    try:
        # FreeRADIUS package scriptlets must not change the host SELinux booleans.
        selinux = root.joinpath("sys/fs/selinux")
        if selinux.is_dir():
            command(
                ["mount", "-t", "tmpfs", "-o", "ro,nosuid,nodev,noexec", "tmpfs", str(selinux)]
            )
            mounted.append(selinux)
        command(
            [*base, "--use-host-config", "install", "fedora-release-container"],
            capture=True,
        )
        command([*base, "install", *packages], capture=True)
    finally:
        unmount_targets(mounted)

    info(m(10060))


def configure_base(root: Path) -> None:
    shutil.copytree(
        SYSROOT,
        root,
        dirs_exist_ok=True,
        symlinks=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    mounted = mount_chroot_filesystems(root)
    try:
        chroot = ["chroot", str(root)]
        command(
            [
                *chroot,
                "/usr/sbin/useradd",
                "--create-home",
                "--user-group",
                "--shell",
                "/bin/bash",
                LOGIN_USER,
            ]
        )
        command([*chroot, "/usr/sbin/usermod", "-aG", "wheel", LOGIN_USER])
        command([*chroot, "/usr/bin/passwd", "--lock", LOGIN_USER])
        sudoers = root.joinpath("etc/sudoers.d/90-router-lab")
        sudoers.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
        sudoers.write_text(f"{LOGIN_USER} ALL=(ALL) NOPASSWD: ALL\n", encoding="utf-8")
        sudoers.chmod(0o440)
        root.joinpath("etc/fstab").write_text("", encoding="utf-8")
        root.joinpath("etc/machine-id").write_text("", encoding="utf-8")
        ssh_conf = root.joinpath("etc/ssh/sshd_config.d/00-router-lab.conf")
        ssh_conf.parent.mkdir(parents=True, exist_ok=True)
        ssh_conf.write_text(
            "HostKey /etc/ssh/ssh_host_ed25519_key\nPermitRootLogin no\n"
            "PasswordAuthentication no\nKbdInteractiveAuthentication no\n"
            f"PubkeyAuthentication yes\nUsePAM yes\nAllowUsers {LOGIN_USER}\n",
            encoding="utf-8",
        )
        sshd_config = root.joinpath("etc/ssh/sshd_config")
        text = sshd_config.read_text(encoding="utf-8") if sshd_config.exists() else ""
        if not re.search(
            r"(?m)^\s*Include\s+/etc/ssh/sshd_config\.d/\*\.conf\s*$", text
        ):
            sshd_config.write_text(
                "Include /etc/ssh/sshd_config.d/*.conf\n" + text, encoding="utf-8"
            )
        _, _, public = client_ssh_key()
        private_host, public_host = shared_host_key()
        ssh_dir = root.joinpath("home", LOGIN_USER, ".ssh")
        ssh_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        ssh_dir.chmod(0o700)
        authorized = ssh_dir.joinpath("authorized_keys")
        authorized.write_text(public.strip() + "\n", encoding="utf-8")
        authorized.chmod(0o600)
        command(
            [
                *chroot,
                "/usr/bin/chown",
                f"{LOGIN_USER}:{LOGIN_USER}",
                f"/home/{LOGIN_USER}/.ssh",
                f"/home/{LOGIN_USER}/.ssh/authorized_keys",
            ]
        )
        for name, value, mode in (
            ("ssh_host_ed25519_key", private_host, 0o600),
            ("ssh_host_ed25519_key.pub", public_host, 0o644),
        ):
            path = root.joinpath("etc/ssh", name)
            path.write_text(value, encoding="utf-8")
            path.chmod(mode)
        root.joinpath("run/sshd").mkdir(parents=True, exist_ok=True)
        command([*chroot, "/usr/sbin/sshd", "-t"])
        getty = root.joinpath(
            "etc/systemd/system/serial-getty@ttyS0.service.d/90-router-lab.conf"
        )
        getty.parent.mkdir(parents=True, exist_ok=True)
        getty.write_text(
            f"[Service]\nExecStart=\nExecStart=-/usr/sbin/agetty --autologin {LOGIN_USER} --noclear %I $TERM\n",
            encoding="utf-8",
        )
        command(
            ["systemctl", "--root", str(root), "disable", "sshd.service", "sshd.socket"]
        )
        command(
            [
                "systemctl",
                "--root",
                str(root),
                "enable",
                "systemd-networkd.service",
                "systemd-networkd-wait-online.service",
                "sshd-vsock.socket",
                "serial-getty@ttyS0.service",
                "qemu-guest-agent.service",
            ]
        )
        post = root.joinpath("usr/local/libexec/post-install-script.sh")
        if not post.is_file():
            fail(m(10204, post))
        command([*chroot, "/usr/bin/bash", "/usr/local/libexec/post-install-script.sh"], capture=True)
        post.unlink()
        post.parent.joinpath("assistant-post-install-script.sh").unlink(missing_ok=True)
    finally:
        unmount_targets(mounted)


def build_rootfs(config: dict[str, Any]) -> None:
    require_root()
    require_commands(
        ["btrfs", "dnf5", "mount", "umount", "chroot", "systemctl", "ssh-keygen"]
    )
    prepare_storage_directories()
    client_ssh_key(create=True)
    packages = read_package_list()
    release = platform.freedesktop_os_release()
    if not release.get("ID") or not release.get("VERSION_ID"):
        fail(m(10205))

    if release["ID"] != "fedora":
        fail(m(10206))

    host = f"{release['ID']}:{release['VERSION_ID']}:{platform.machine()}"
    metadata_path = DEVELOPMENT.joinpath("dnf-root.json")
    if DNF_ROOT.exists() or DNF_ROOT.is_symlink():
        check_subvolume(DNF_ROOT)
        properties = command(
            ["btrfs", "property", "get", "-ts", str(DNF_ROOT), "ro"], capture=True
        )
        if properties.stdout.strip() != "ro=false":
            fail(m(10207, DNF_ROOT))
        metadata = read_json(metadata_path)
        old = metadata.get("packages")
        if (
            metadata.get("host") != host
            or not isinstance(old, list)
            or not all(isinstance(p, str) for p in old)
        ):
            fail(m(10208, metadata_path))
        removed = sorted(set(old) - set(packages))
        if removed:
            fail(m(10209, ', '.join(removed), DNF_ROOT, metadata_path))
    else:
        if metadata_path.exists():
            fail(m(10210, metadata_path))
        command(["btrfs", "subvolume", "create", str(DNF_ROOT)])
        atomic_json(metadata_path, {"host": host, "packages": []})
    install_packages(DNF_ROOT, release["VERSION_ID"], packages)
    atomic_json(metadata_path, {"host": host, "packages": packages})
    # if command(
    #     ["btrfs", "subvolume", "list", "-o", str(DNF_ROOT)], capture=True
    # ).stdout.strip():
    #     fail(f"DNF root contains nested subvolumes: {DNF_ROOT}")
    temporary = DEVELOPMENT.joinpath(f".base-build-{os.getpid()}")
    previous = DEVELOPMENT.joinpath(f".base-previous-{os.getpid()}")
    for path in (temporary, previous):
        if path.exists() or path.is_symlink():
            fail(m(10211, path))
    command(["btrfs", "subvolume", "snapshot", str(DNF_ROOT), str(temporary)])
    try:
        configure_base(temporary)
        if command(
            ["btrfs", "subvolume", "list", "-o", str(temporary)], capture=True
        ).stdout.strip():
            fail(m(10212, temporary))
        command(["btrfs", "property", "set", "-ts", str(temporary), "ro", "true"])
        if BASE_ROOT.exists() or BASE_ROOT.is_symlink():
            check_subvolume(BASE_ROOT)
            BASE_ROOT.rename(previous)
        try:
            temporary.rename(BASE_ROOT)
        except OSError:
            if previous.exists():
                previous.rename(BASE_ROOT)
            raise
        if previous.exists():
            delete_subvolume(previous)
    finally:
        if temporary.exists():
            delete_subvolume(temporary)
    info(m(10253, BASE_ROOT))


def rootfs_status() -> None:
    for name, path in (("DNF", DNF_ROOT), (m(10300), BASE_ROOT)):
        if path.exists():
            check_subvolume(path)
            properties = command(
                ["btrfs", "property", "get", "-ts", str(path), "ro"], capture=True
            )
            info(m(10254, name, path, properties.stdout.strip()))
        else:
            info(m(10255, name))


def instance_path(root: Path, relative: str) -> Path:
    path = root
    for part in Path(relative).parts:
        if part in {"", ".", "..", "/"}:
            fail(m(10213, relative))
        path = path.joinpath(part)
        if path.is_symlink():
            fail(m(10214, path))
    return path


def configure_dnf_mounts(root: Path, shares: list[HostShare]) -> None:
    units = instance_path(root, "etc/systemd/system")
    wants = instance_path(root, "etc/systemd/system/local-fs.target.wants")
    wants.mkdir(parents=True, exist_ok=True)
    marker = "# Managed by router-lab DNF shares\n"
    expected: dict[str, HostShare] = {}
    for share in shares:
        if share.tag not in {"rlab-dnf-cache", "rlab-dnf-repos"}:
            continue
        name = command(
            ["systemd-escape", "--path", "--suffix=mount", share.path], capture=True
        ).stdout.strip()
        if not name or Path(name).name != name or name in expected:
            fail(m(10215, share.path, name))
        expected[name] = share

    for unit in units.glob("*.mount"):
        if unit.is_symlink() or not unit.is_file():
            continue
        if not unit.read_text(encoding="utf-8").startswith(marker):
            continue
        if unit.name not in expected:
            link = wants.joinpath(unit.name)
            if link.exists() or link.is_symlink():
                if not link.is_symlink() or os.readlink(link) != f"../{unit.name}":
                    fail(m(10216, link))
                link.unlink()
            unit.unlink()

    for name, share in expected.items():
        unit = units.joinpath(name)
        if unit.is_symlink() or (
            unit.exists() and not unit.read_text(encoding="utf-8").startswith(marker)
        ):
            fail(m(10217, unit))
        link = wants.joinpath(name)
        if link.exists() or link.is_symlink():
            if not link.is_symlink() or os.readlink(link) != f"../{name}":
                fail(m(10216, link))
        where = share.path.replace("%", "%%")
        unit.write_text(
            f"{marker}[Unit]\nDescription=Router lab DNF virtiofs share\n\n"
            f"[Mount]\nWhat={share.tag}\nWhere={where}\nType=virtiofs\n"
            f"Options={share.mode}\n\n[Install]\nWantedBy=local-fs.target\n",
            encoding="utf-8",
        )
        if not link.is_symlink():
            link.symlink_to(Path("..").joinpath(name))


def configure_instance(root: Path, name: str, config: dict[str, Any]) -> None:
    instance_path(root, "etc/hostname").write_text(name + "\n", encoding="utf-8")
    hosts = instance_path(root, "etc/hosts")
    text = hosts.read_text(encoding="utf-8") if hosts.exists() else ""
    text = "\n".join(
        line for line in text.splitlines() if "# router-lab-managed" not in line
    )
    hosts.write_text(
        text.rstrip() + f"\n127.0.1.1 {name} # router-lab-managed\n", encoding="utf-8"
    )
    network = instance_path(root, "etc/systemd/network")
    network.mkdir(parents=True, exist_ok=True)

    if name == "isp":
        for role in ("peer", "upstream"):
            instance_path(root, f"etc/systemd/network/10-router-lab-{role}.link").write_text(
                f"[Match]\nMACAddress={stable_mac(name, role)}\n\n"
                f"[Link]\nName={role}\n",
                encoding="utf-8",
            )
        instance_path(root, "etc/systemd/network/10-router-lab-isp-svc.netdev").write_text(
            "[NetDev]\nName=isp-svc\nKind=dummy\n", encoding="utf-8",
        )
        instance_path(root, "etc/systemd/network/10-router-lab-isp-svc.network").write_text(
            "[Match]\nName=isp-svc\n\n[Link]\nRequiredForOnline=no\n\n"
            "[Network]\nAddress=198.18.0.1/32\nAddress=2001:db8:ffff::1/128\n"
            "LinkLocalAddressing=no\n",
            encoding="utf-8",
        )
        instance_path(root, "etc/systemd/network/10-router-lab-isp-ppp.network").write_text(
            "[Match]\nName=isp-ppp*\n\n[Link]\nUnmanaged=yes\n", encoding="utf-8",
        )
        instance_path(root, "etc/systemd/network/80-router-lab-peer.network").write_text(
            f"[Match]\nMACAddress={stable_mac(name, 'peer')}\n\n"
            "[Network]\nDHCP=no\nLinkLocalAddressing=yes\nIPv6AcceptRA=no\n",
            encoding="utf-8",
        )
        instance_path(root, "etc/systemd/network/80-router-lab-upstream.network").write_text(
            f"[Match]\nMACAddress={stable_mac(name, 'upstream')}\n\n"
            "[Network]\nDHCP=yes\nIPv6AcceptRA=yes\n\n"
            "[DHCPv4]\nUseDNS=yes\nRouteMetric=100\n",
            encoding="utf-8",
        )
    elif name == "router":
            # 给 router 配置 WAN 和 LAN 接口的 systemd 链接文件（命名）
            instance_path(root, f"etc/systemd/network/10-router-lab-wan.link").write_text(
                f"[Match]\nMACAddress={stable_mac(name, 'wan')}\n\n"
                f"[Link]\nName=wan\n",
                encoding="utf-8",
            )
            instance_path(root, f"etc/systemd/network/10-router-lab-lan1.link").write_text(
                f"[Match]\nMACAddress={stable_mac(name, 'lan1')}\n\n"
                f"[Link]\nName=lan1\n",
                encoding="utf-8",
            )
            instance_path(root, f"etc/systemd/network/10-router-lab-lan2.link").write_text(
                f"[Match]\nMACAddress={stable_mac(name, 'lan2')}\n\n"
                f"[Link]\nName=lan2\n",
                encoding="utf-8",
            )
    else:
        instance_path(root, "etc/systemd/network/80-router-lab-client.network").write_text(
            f"[Match]\nMACAddress={stable_mac(name, 'lan')}\n\n[Network]\nDHCP=yes\n"
            f"IPv6AcceptRA=yes\n\n[DHCPv4]\nUseDNS=yes\nRouteMetric=100\n",
            encoding="utf-8",
        )
    fstab = instance_path(root, "etc/fstab")
    text = fstab.read_text(encoding="utf-8") if fstab.exists() else ""
    lines = [
        line for line in text.splitlines() if not line.endswith("# router-lab-managed")
    ]
    shares = shares_for_vm(name, config)
    for share in shares:
        mountpoint = Path(share.path)
        instance_path(root, str(mountpoint).lstrip("/")).mkdir(
            parents=True, exist_ok=True
        )
        if share.tag in {"rlab-dnf-cache", "rlab-dnf-repos"}:
            continue
        escaped = (
            str(mountpoint)
            .replace("\\", "\\134")
            .replace(" ", "\\040")
            .replace("\t", "\\011")
        )
        lines.append(
            f"{share.tag} {escaped} virtiofs defaults,{share.mode} 0 0 # router-lab-managed"
        )
    fstab.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    configure_dnf_mounts(root, shares)


def create_vm_root(name: str, config: dict[str, Any]) -> tuple[Path, bool]:
    root = VM_ROOTS.joinpath(name)
    if root.exists() or root.is_symlink():
        check_subvolume(root)
        configure_instance(root, name, config)
        return root, False
    check_subvolume(BASE_ROOT)
    readonly = command(
        ["btrfs", "property", "get", "-ts", str(BASE_ROOT), "ro"], capture=True
    )
    if readonly.stdout.strip() != "ro=true":
        fail(m(10218, BASE_ROOT))
    command(["btrfs", "subvolume", "snapshot", str(BASE_ROOT), str(root)])
    try:
        configure_instance(root, name, config)
        if name == "isp":
            command(["systemctl", "--root", str(root), "set-default", "isp-ppp.target"])
    except Exception:
        delete_subvolume(root)
        raise
    return root, True


def prepare_kernel(root: Path) -> tuple[Path, Path]:
    version = platform.release()
    modules = Path("/usr/lib/modules").joinpath(version)
    kernel = modules.joinpath("vmlinuz")
    if not kernel.is_file():
        kernel = Path("/boot").joinpath(f"vmlinuz-{version}")
    if not kernel.is_file() or not modules.is_dir():
        fail(m(10219, version))
    destination = instance_path(root, f"usr/lib/modules/{version}")
    marker = instance_path(root, f"var/lib/router-lab/host-modules/{version}")
    if (
        marker.is_file()
        and marker.read_text(encoding="utf-8").strip() == version
        and not destination.is_dir()
    ):
        fail(m(10220, destination))
    if not marker.is_file() or marker.read_text(encoding="utf-8").strip() != version:
        if destination.exists():
            fail(m(10221, destination))
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary_modules = instance_path(
            root, f"usr/lib/modules/.router-lab-{version}"
        )
        if temporary_modules.exists():
            fail(m(10222, temporary_modules))
        try:
            shutil.copytree(modules, temporary_modules, symlinks=True)
            temporary_modules.rename(destination)
        finally:
            if temporary_modules.exists():
                shutil.rmtree(temporary_modules)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(version + "\n", encoding="utf-8")
    initrd = BOOT_DIR.joinpath(f"initramfs-{version}.img")
    if initrd.is_symlink():
        fail(m(10223, initrd))
    if not initrd.is_file():
        require_commands(["dracut"])
        temporary = BOOT_DIR.joinpath(f".initramfs-{version}-{os.getpid()}")
        if temporary.exists() or temporary.is_symlink():
            fail(m(10224, temporary))
        try:
            command(
                [
                    "dracut",
                    "--force",
                    "--no-hostonly",
                    "--add",
                    "virtiofs",
                    "--force-drivers",
                    "virtio_pci virtiofs virtio_net virtio_console vsock vmw_vsock_virtio_transport",
                    str(temporary),
                    version,
                ]
            )
            temporary.chmod(0o644)
            temporary.rename(initrd)
        finally:
            temporary.unlink(missing_ok=True)
    return kernel, initrd
