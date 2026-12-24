from __future__ import annotations

import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Sequence

from .common import fail, info, require_commands, require_root
from .config import network_index, stable_mac, validate_vm_name
from .constants import MANAGED_NAMESPACE
from .translation import m


NETWORKS = {"router-lab-peer": "rl-peer", "router-lab-lan1": "rl-lan1", "router-lab-lan2": "rl-lan2"}


def network_xml(name: str, bridge: str) -> str:
    root = ET.Element("network")
    ET.SubElement(root, "name").text = name
    metadata = ET.SubElement(root, "metadata")
    ET.SubElement(metadata, f"{{{MANAGED_NAMESPACE}}}managed").text = "true"
    ET.SubElement(root, "bridge", {"name": bridge})
    ET.register_namespace("lab", MANAGED_NAMESPACE)
    return ET.tostring(root, encoding="unicode", xml_declaration=True)


def validate_network(name: str, bridge: str, xml: str) -> None:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as error:
        fail(m(10323, name, error))
    marker = root.find(f"./metadata/{{{MANAGED_NAMESPACE}}}managed")
    actual_bridge = root.find("bridge")
    if (
        root.tag != "network"
        or root.findtext("name") != name
        or marker is None
        or marker.text != "true"
        or root.attrib
        or any(child.tag not in {"name", "uuid", "metadata", "bridge", "mac"} for child in root)
        or len(root.findall("bridge")) != 1
        or len(root.findall("name")) != 1
        or actual_bridge is None
        or actual_bridge.get("name") != bridge
        or any(key not in {"name", "stp", "delay"} for key in actual_bridge.attrib)
    ):
        fail(m(10324, name))


def ensure_network(config: dict[str, Any]) -> None:
    """创建或验证不提供主机地址、DHCP 和转发的 libvirt 隔离网络。"""
    from .virtualization import virsh

    require_root()
    require_commands(["virsh"])
    defined = set(virsh("net-list", "--all", "--name").stdout.split())
    active = set(virsh("net-list", "--name").stdout.split())
    for name, bridge in NETWORKS.items():
        if name not in defined:
            with tempfile.TemporaryDirectory(prefix="router-lab-network-") as directory:
                path = Path(directory).joinpath("network.xml")
                path.write_text(network_xml(name, bridge), encoding="utf-8")
                virsh("net-define", str(path), "--validate")
        else:
            validate_network(name, bridge, virsh("net-dumpxml", name, "--inactive").stdout)
        if name in active:
            validate_network(name, bridge, virsh("net-dumpxml", name).stdout)
        else:
            virsh("net-start", name)


def set_vm_links(
    names: Sequence[str],
    config: dict[str, Any],
    interface: str | None,
    state: str | None,
) -> None:
    """查询或切换路由器和客户端的实时网络链路，不管理 ISP 网卡。"""
    from .virtualization import (
        display_domain_state,
        domain_state,
        ensure_managed_domain,
        is_stopped,
        virsh,
    )

    if state not in {None, "up", "down"}:
        fail(m(10314, state))
    selected: list[tuple[str, str, str]] = []
    for name in names:
        validate_vm_name(name, config)
        role = interface if interface is not None else (
            "wan" if name == "router" else "lan"
        )
        if name == "isp" or role not in {"lan", "wan"} or (
            role == "wan" and name != "router"
        ):
            fail(m(10315, name, role))
        selected.append((name, role, stable_mac(name, role)))

    links: list[tuple[str, str, str, str]] = []
    for name, role, mac in selected:
        if state is None:
            vm_state = domain_state(name)
            if vm_state is None:
                links.append((name, role, mac, "not-defined"))
                continue
            ensure_managed_domain(name)
        else:
            ensure_managed_domain(name)
            vm_state = domain_state(name)
        if state is None and is_stopped(vm_state):
            links.append((name, role, mac, "not-started"))
            continue
        if vm_state not in {"running", "blocked", "paused"}:
            fail(m(10316, name, display_domain_state(vm_state) if vm_state else m(10280)))
        try:
            domain = ET.fromstring(virsh("dumpxml", name).stdout)
        except ET.ParseError as error:
            fail(m(10229, name, error))
        network = "router-lab-peer" if role == "wan" else f"router-lab-lan{network_index(name)}"
        matches = [
            device for device in domain.findall("./devices/interface")
            if (address := device.find("mac")) is not None
            and address.get("address", "").lower() == mac
        ]
        source = matches[0].find("source") if len(matches) == 1 else None
        if (
            len(matches) != 1
            or matches[0].get("type") != "network"
            or source is None
            or source.get("network") != network
        ):
            fail(m(10317, name, role, mac, network))
        links.append((name, role, mac, vm_link_state(name, mac)))

    for name, role, mac, current in links:
        if current == "not-defined":
            info(m(10266, name))
            continue
        if current == "not-started":
            info(m(10322, name))
            continue
        if state is not None and current != state:
            virsh("domif-setlink", name, mac, state)
            current = vm_link_state(name, mac)
            if current != state:
                fail(m(10318, name, role, state, current))
        info(m(10319, name, role, mac, m(10283) if current == "up" else m(10284)))


def vm_link_state(name: str, mac: str) -> str:
    from .virtualization import virsh

    output = virsh("domif-getlink", name, mac).stdout.strip()
    fields = output.split()
    if len(fields) != 2 or fields[0].lower() != mac or fields[1] not in {"up", "down"}:
        fail(m(10320, name, mac, output))
    return fields[1]
