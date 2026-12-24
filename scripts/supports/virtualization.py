from __future__ import annotations

import os
import platform
import shlex
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Sequence

from .common import *
from .config import *
from .constants import *
from .rootfs import *
from .network import *
from .translation import m

"libvirt 虚拟机生命周期与域 XML 管理。"


class VirtualMachineManager:
    """创建、启动、停止、删除虚拟机并查询状态。"""

    def create(self, name: str, config: dict[str, Any]) -> None:
        """按 config 创建虚拟机 name；已有定义通过检查后保持不变。"""
        vm_create(name, config)

    def start(self, names: Sequence[str], config: dict[str, Any]) -> None:
        """按 config 启动 names 中的虚拟机；启动前检查资源和根目录状态。"""
        start_vms(names, config)

    def stop(self, name: str, config: dict[str, Any]) -> None:
        """按 config 的超时设置正常关闭虚拟机 name。"""
        stop_vm(name, config)

    def delete(
        self,
        name: str,
        config: dict[str, Any],
        delete_data: bool,
        confirmed: bool,
        *,
        stop: bool = False,
    ) -> None:
        """按 config 删除虚拟机 name；delete_data 请求删除持久数据。

        confirmed 确认删除持久数据，stop 允许先正常关闭虚拟机。
        """
        vm_delete(name, config, delete_data, confirmed, stop=stop)

    def status(self, names: Sequence[str]) -> None:
        """显示 names 中虚拟机的 libvirt 状态。"""
        vm_status(names)


VIRTUAL_MACHINES = VirtualMachineManager()


def virsh(
    *args: str, capture: bool = True, check: bool = True
) -> subprocess.CompletedProcess[str]:
    """对系统 libvirt 执行 virsh 的 args，返回命令结果。

    capture 控制捕获输出；check 为真时命令失败会抛出错误。
    """
    return command(
        ["virsh", "-c", "qemu:///system", *args], capture=capture, check=check
    )


def defined_domains() -> set[str]:
    """返回 libvirt 中全部已定义域的名称集合。"""
    result = virsh("list", "--all", "--name")
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def domain_state(name: str) -> str | None:
    """查询域 name 并返回小写状态文本；域不存在时返回 None。"""
    result = virsh("domstate", name, check=False)
    if result.returncode:
        detail = result.stderr.strip()
        lowered = detail.lower()
        if (
            "failed to get domain" in lowered
            or "no domain with matching name" in lowered
        ):
            return None
        fail(m(10225, name, detail or m(10252, result.returncode)))
    return result.stdout.strip().lower()


def is_stopped(state: str | None) -> bool:
    """判断域状态 state 是否表示已关机，返回布尔值。"""
    return state == "shutoff" or (state is not None and state.startswith("shut off"))


def display_domain_state(state: str) -> str:
    """本地化已知 libvirt 状态，保留未知状态原文。"""
    states = {
        "running": m(10273),
        "idle": m(10290),
        "blocked": m(10291),
        "paused": m(10292),
        "in shutdown": m(10293),
        "shut off": m(10294),
        "crashed": m(10295),
        "pmsuspended": m(10296),
        "no state": m(10297),
        "dying": m(10298),
        "shutdown": m(10299),
        "shutoff": m(10307),
    }
    return states.get(state, state)


def ensure_managed_domain(name: str) -> None:
    """确认域 name 存在且带有 router-lab 管理标记，否则抛错。"""
    if name not in defined_domains():
        fail(m(10226, name))
    result = virsh("dumpxml", name)
    if MANAGED_NAMESPACE not in result.stdout:
        fail(m(10227, name))


def wait_for_domain_stop(name: str, timeout: int) -> None:
    """等待域 name 正常关机；超过 timeout 秒时抛错，不强制停止。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = domain_state(name)
        if is_stopped(state):
            return
        time.sleep(2)
    fail(m(10228, name, timeout))


def make_domain_xml(
    name: str,
    config: dict[str, Any],
    vm_root: Path,
    kernel: Path,
    initrd: Path,
) -> str:
    """生成并返回虚拟机 name 的 libvirt 域 XML。

    config 提供资源和共享配置；vm_root 是持久根子卷。
    """
    require_virtiofs_memory(config)
    root = ET.Element("domain", {"type": "kvm"})
    ET.SubElement(root, "name").text = name
    ET.SubElement(root, "uuid").text = str(uuid.uuid4())
    metadata = ET.SubElement(root, "metadata")
    ET.SubElement(metadata, f"{{{MANAGED_NAMESPACE}}}managed").text = "true"
    role = "router" if name == "router" else "client"
    memory_mib = config[f"{role}_memory_gib"] * 1024
    vcpu = configured_vcpus(name, config)
    ET.SubElement(root, "memory", {"unit": "MiB"}).text = str(memory_mib)
    ET.SubElement(root, "currentMemory", {"unit": "MiB"}).text = str(memory_mib)
    backing = ET.SubElement(root, "memoryBacking")
    ET.SubElement(backing, "source", {"type": "memfd"})
    ET.SubElement(backing, "access", {"mode": "shared"})
    ET.SubElement(root, "vcpu", {"placement": "static"}).text = str(vcpu)
    cpu = ET.SubElement(root, "cpu", {"mode": "host-passthrough"})
    ET.SubElement(
        cpu,
        "topology",
        {"sockets": "1", "dies": "1", "cores": str(vcpu), "threads": "1"},
    )
    ET.SubElement(root, "os")
    os_element = root.find("os")
    assert os_element is not None
    ET.SubElement(
        os_element, "type", {"arch": platform.machine(), "machine": "q35"}
    ).text = "hvm"
    ET.SubElement(os_element, "kernel").text = str(kernel)
    ET.SubElement(os_element, "initrd").text = str(initrd)
    ET.SubElement(os_element, "cmdline").text = (
        "root=virtiofs:root rootfstype=virtiofs rw console=tty0 console=ttyS0,115200n8"
    )
    ET.SubElement(root, "features")
    features = root.find("features")
    assert features is not None
    ET.SubElement(features, "acpi")
    ET.SubElement(features, "apic")
    ET.SubElement(root, "clock", {"offset": "utc"})
    ET.SubElement(root, "on_poweroff").text = "destroy"
    ET.SubElement(root, "on_reboot").text = "restart"
    ET.SubElement(root, "on_crash").text = "destroy"
    devices = ET.SubElement(root, "devices")

    root_share = HostShare(str(vm_root), "root", "rw")
    for share in [root_share, *shares_for_vm(name, config)]:
        filesystem = ET.SubElement(
            devices, "filesystem", {"type": "mount", "accessmode": "passthrough"}
        )
        ET.SubElement(filesystem, "driver", {"type": "virtiofs", "queue": "1024"})
        ET.SubElement(filesystem, "source", {"dir": share.path})
        ET.SubElement(filesystem, "target", {"dir": share.tag})
        if share.mode == "ro":
            ET.SubElement(filesystem, "readonly")
    vsock = ET.SubElement(devices, "vsock", {"model": "virtio"})
    ET.SubElement(vsock, "cid", {"auto": "no", "address": str(vsock_cid(name))})
    for kind, source, mac in vm_interfaces(name, config):
        interface = ET.SubElement(devices, "interface", {"type": kind})
        ET.SubElement(interface, "mac", {"address": mac})
        ET.SubElement(interface, "source", {kind: source})
        ET.SubElement(interface, "model", {"type": "virtio"})
        ET.SubElement(interface, "link", {"state": "up"})
    serial = ET.SubElement(devices, "serial", {"type": "pty"})
    ET.SubElement(serial, "target", {"type": "isa-serial", "port": "0"})
    console = ET.SubElement(devices, "console", {"type": "pty"})
    ET.SubElement(console, "target", {"type": "serial", "port": "0"})
    channel = ET.SubElement(devices, "channel", {"type": "unix"})
    ET.SubElement(channel, "source", {"mode": "bind"})
    ET.SubElement(
        channel, "target", {"type": "virtio", "name": "org.qemu.guest_agent.0"}
    )
    ET.SubElement(devices, "memballoon", {"model": "virtio"})
    ET.register_namespace("lab", MANAGED_NAMESPACE)
    return ET.tostring(root, encoding="unicode", xml_declaration=True)


def vm_interfaces(name: str, config: dict[str, Any]) -> list[tuple[str, str, str]]:
    if name == "router":
        return [
            ("network", "router-lab-peer", stable_mac(name, "wan")),
            ("network", "router-lab-lan1", stable_mac(name, "lan1")),
            ("network", "router-lab-lan2", stable_mac(name, "lan2")),
        ]
    elif name == "isp":
        return [
            ("network", "router-lab-peer", stable_mac(name, "peer")),
            ("bridge", config["upstream_bridge"], stable_mac(name, "upstream")),
        ]
    else:
        return [
            ("network", f"router-lab-lan{network_index(name)}", stable_mac(name, "lan")),
        ]


def configured_vcpus(name: str, config: dict[str, Any]) -> int:
    """根据 config 返回 name 的 vCPU 数；路由器配置为 auto 时使用主机 CPU 的一半。"""
    value = config["router_vcpus"] if name == "router" else config["client_vcpus"]
    if value == "auto":
        return max(1, (os.cpu_count() or 1) // 2)
    return value


def ensure_vsock_domain(name: str, config: dict[str, Any] | None = None) -> None:
    """确认域 name 使用预期 VSOCK；提供 config 时同时检查 virtiofs 定义。"""
    try:
        root = ET.fromstring(virsh("dumpxml", "--inactive", name).stdout)
    except ET.ParseError as error:
        fail(m(10229, name, error))
    cid = root.find("./devices/vsock/cid")
    if cid is None or cid.get("address") != str(vsock_cid(name)):
        fail(m(10230, name))
    if config is not None:
        require_virtiofs_memory(config)
        actual_interfaces = []
        for interface in root.findall("./devices/interface"):
            kind = interface.get("type")
            source = interface.find("source")
            mac = interface.find("mac")
            if kind not in {"network", "bridge"} or source is None or mac is None:
                fail(m(10326, name))
            actual_source = source.get(kind)
            if actual_source is None:
                fail(m(10326, name))
            actual_interfaces.append((kind, actual_source, mac.get("address", "").lower()))
        if sorted(actual_interfaces) != sorted(vm_interfaces(name, config)):
            fail(m(10326, name))
        access = root.find("./memoryBacking/access")
        if access is None or access.get("mode") != "shared":
            fail(m(10231, name, name))
        expected = {
            share.tag: (share.path, share.mode) for share in shares_for_vm(name, config)
        }
        expected["root"] = (str(VM_ROOTS.joinpath(name)), "rw")
        filesystems = root.findall("./devices/filesystem")
        actual = {}
        for filesystem in filesystems:
            source = filesystem.find("source")
            target = filesystem.find("target")
            driver = filesystem.find("driver")
            if (
                source is None
                or target is None
                or driver is None
                or driver.get("type") != "virtiofs"
                or filesystem.get("type", "mount") != "mount"
                or filesystem.get("accessmode") != "passthrough"
            ):
                fail(m(10232, name, name))
            tag = target.get("dir")
            mode = "ro" if filesystem.find("readonly") is not None else "rw"
            if not tag or tag in actual:
                fail(m(10233, name, name))
            actual[tag] = (source.get("dir"), mode)
        if actual != expected:
            fail(m(10232, name, name))


def require_virtiofs_memory(config: dict[str, Any]) -> None:
    """检查 config 已为 virtiofs 启用共享内存。"""
    if not config["shared_memory"]:
        fail(m(10234))


def validate_vm_shares(name: str, config: dict[str, Any]) -> None:
    """检查 config 中虚拟机 name 的 virtiofs 共享内存和目录。"""
    require_virtiofs_memory(config)
    for share in shares_for_vm(name, config):
        path = Path(share.path)
        if not path.is_dir():
            fail(m(10235, path))


def validate_kvm_and_storage() -> None:
    """检查 KVM、存储工具和 libvirt 连接是否可用。"""
    require_commands(["virsh", "btrfs", "ssh-keygen", "systemd-escape"])
    if not Path("/dev/kvm").exists():
        fail(m(10236))
    virsh("uri")


def update_domain_kernel(name: str, kernel: Path, initrd: Path) -> None:
    try:
        root = ET.fromstring(virsh("dumpxml", "--inactive", name).stdout)
    except ET.ParseError as error:
        fail(m(10229, name, error))
    kernel_element = root.find("./os/kernel")
    initrd_element = root.find("./os/initrd")
    if kernel_element is None or initrd_element is None:
        fail(m(10237, name))
    if kernel_element.text == str(kernel) and initrd_element.text == str(initrd):
        return
    kernel_element.text = str(kernel)
    initrd_element.text = str(initrd)
    xml_path = DEVELOPMENT.joinpath(f".{name}.xml")
    try:
        xml_path.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")
        virsh("define", "--validate", str(xml_path))
    finally:
        xml_path.unlink(missing_ok=True)


def vm_create(name: str, config: dict[str, Any]) -> None:
    """按 config 创建虚拟机 name 的资源和 libvirt 定义，已有定义保持不变。"""
    require_root()
    progress(m(10048, name))
    validate_vm_name(name, config)
    validate_kvm_and_storage()
    if name in defined_domains():
        ensure_managed_domain(name)
        ensure_vsock_domain(name, config)
        info(m(10256, name))
        return
    validate_vm_shares(name, config)
    client_ssh_key()
    info(m(10049, name))
    ensure_network(config)
    info(m(10050, name))
    prepare_storage_directories()
    vm_root, created = create_vm_root(name, config)
    vcpu = configured_vcpus(name, config)
    role = "router" if name == "router" else "client"
    memory_gib = config[f"{role}_memory_gib"]
    xml_path = DEVELOPMENT.joinpath(f".{name}.xml")
    try:
        kernel, initrd = prepare_kernel(vm_root)
        qemu_can_access(kernel)
        qemu_can_access(initrd)
        xml = make_domain_xml(name, config, vm_root, kernel, initrd)
        xml_path.write_text(xml, encoding="utf-8")
        info(m(10051, name))
        command(
            ["virsh", "-c", "qemu:///system", "define", "--validate", str(xml_path)]
        )
    except Exception:
        if created:
            delete_subvolume(vm_root)
        raise
    finally:
        xml_path.unlink(missing_ok=True)
    info(m(10257, name, vcpu, memory_gib))


def available_memory_bytes() -> int:
    """读取并返回主机当前可用内存字节数。"""
    for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    fail(m(10238))


def start_vms(names: Sequence[str], config: dict[str, Any]) -> None:
    """按 config 检查资源并启动 names 中已停止的虚拟机。"""
    require_root()
    progress(m(10052))
    for name in names:
        ensure_managed_domain(name)
    states = {name: domain_state(name) for name in names}
    if any((state is None for state in states.values())):
        fail(m(10239))
    for name, state in states.items():
        if is_stopped(state):
            ensure_vsock_domain(name, config)
            validate_vm_shares(name, config)
    total_gib = sum(
        (
            (
                config["router_memory_gib"]
                if name == "router"
                else config["client_memory_gib"]
            )
            for name, state in states.items()
            if is_stopped(state)
        )
    )
    required_bytes = total_gib * 1024**3 + 2 * 1024**3
    available = available_memory_bytes()
    if total_gib and available < required_bytes:
        fail(m(10240, total_gib, available / 1024**3))
    starting = [name for name, state in states.items() if is_stopped(state)]
    if starting:
        client_ssh_key()
        prepare_storage_directories()
    info(m(10053))
    ensure_network(config)
    started: list[str] = []
    try:
        for name in names:
            state = states[name]
            if not is_stopped(state):
                info(m(10258, name))
                continue
            info(m(10054, name))
            vm_root = VM_ROOTS.joinpath(name)
            check_subvolume(vm_root)
            kernel, initrd = prepare_kernel(vm_root)
            qemu_can_access(kernel)
            qemu_can_access(initrd)
            update_domain_kernel(name, kernel, initrd)
            info(m(10055, name))
            command(["virsh", "-c", "qemu:///system", "start", name])
            started.append(name)
            info(m(10259, name))
    except Exception:
        if started:
            info(m(10260, ", ".join(started)))
        raise


def stop_vm(name: str, config: dict[str, Any]) -> None:
    """按 config 的超时设置正常关闭虚拟机 name。"""
    require_root()
    ensure_managed_domain(name)
    state = domain_state(name)
    if state is None:
        fail(m(10241, name))
    if is_stopped(state):
        info(m(10261, name))
        return
    progress(m(10056, name))
    virsh("shutdown", name)
    wait_for_domain_stop(name, config["shutdown_timeout"])
    info(m(10262, name))


def vm_delete(
    name: str,
    config: dict[str, Any],
    delete_data: bool = False,
    confirmed: bool = True,
    *,
    stop: bool = True,
) -> None:
    """按 config 删除受管虚拟机 name；默认保留根子卷。

    delete_data 请求删除持久数据，confirmed 确认该操作，stop 允许先正常关机。
    """
    require_root()
    progress(m(10057, name))
    validate_vm_name(name, config, allow_removed=True)
    if delete_data and not confirmed:
        fail(m(10242))
    if name not in defined_domains():
        root = VM_ROOTS.joinpath(name)
        if delete_data and (root.exists() or root.is_symlink()):
            delete_subvolume(root)
            info(m(10263, name))
        else:
            info(m(10038, name))
        return
    ensure_managed_domain(name)
    state = domain_state(name)
    if state is None:
        fail(m(10241, name))
    if not is_stopped(state):
        if not stop:
            fail(m(10243, name))
        stop_vm(name, config)
        state = domain_state(name)
        if not is_stopped(state):
            fail(m(10244, name))
    info(m(10058, name))
    if delete_data:
        info(m(10059, name))
        delete_subvolume(VM_ROOTS.joinpath(name))
    virsh("undefine", name)
    info(m(10264, name) if delete_data else m(10265, name))


def vm_status(names: Sequence[str]) -> None:
    """输出 names 中各虚拟机的状态或未定义信息。"""
    for name in names:
        state = domain_state(name)
        if state is None:
            info(m(10266, name))
            continue
        info(m(10267, name, display_domain_state(state)))


def ssh_vm(
    name: str,
    config: dict[str, Any],
    identity_file: str | None,
    remote_command: Sequence[str] = (),
) -> None:
    """通过 VSOCK SSH 连接虚拟机 name；config 是当前实验配置。

    identity_file 可覆盖默认客户端私钥路径；remote_command 是传给 SSH 的远程命令及参数。
    """
    ensure_managed_domain(name)
    ensure_vsock_domain(name)
    state = domain_state(name)
    if state not in {"running", "blocked", "paused"}:
        fail(m(10245, name, state))
    private = Path(identity_file) if identity_file else client_ssh_key()[0]
    if private.resolve().is_relative_to(DEVELOPMENT.joinpath("ssh-hostkeys").resolve()):
        fail(m(10149))
    if not private.is_file():
        fail(m(10246, private))
    proxy = Path("/usr/lib/systemd/systemd-ssh-proxy")
    if not proxy.is_file() or not os.access(proxy, os.X_OK):
        fail(m(10247, proxy))
    verbose = ["-v"] if config.get("verbose", False) else []
    r = command(
        [
            "ssh",
            "-i",
            str(private),
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            f"ProxyCommand={shlex.quote(str(proxy))} %h %p",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            f"UserKnownHostsFile=/dev/null",
            "-o",
            "ConnectTimeout=5",
            *verbose,
            f"{LOGIN_USER}@vsock%{vsock_cid(name)}",
            *remote_command,
        ],
        capture=False,
        check=False,
    )
    info(m(10308, r.returncode))


def vm_console(name: str) -> None:
    """连接运行中的虚拟机 name 的串口控制台。"""
    ensure_managed_domain(name)
    if domain_state(name) not in {"running", "blocked", "paused"}:
        fail(m(10248, name))
    command(["virsh", "-c", "qemu:///system", "console", name, "--safe"], capture=False)
