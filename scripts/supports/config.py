from __future__ import annotations

import fcntl
import hashlib
import os
import pwd
import re
import shlex
from pathlib import Path
from typing import Any

from .common import *
from .constants import *
from .translation import m

"配置与虚拟机名称管理。"


class ConfigManager:
    """读取 config.yaml，并提供配置后的虚拟机名称。"""

    def read(self, path: Path = CONFIG_PATH) -> dict[str, Any]:
        """读取并校验配置文件；参数 path 指定配置文件，返回校验后的配置字典。"""
        return parse_config(path)

    def vm_names(self, config: dict[str, Any]) -> list[str]:
        """根据 config 中的客户端数量返回路由器和全部客户端名称。"""
        return vm_names(config)


CONFIG = ConfigManager()


def parse_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """读取并验证 path 中的配置，返回包含默认值的配置字典。"""
    result: dict[str, Any] = {
        "clients": 5,
        "router_vcpus": "auto",
        "router_memory_gib": 16,
        "client_vcpus": 2,
        "client_memory_gib": 4,
        "shared_memory": True,
        "project_share": "/data/DevelopmentRoot",
        "dnf_cache_share": "/var/cache/libdnf5",
        "dnf_repos_share": "/var/lib/dnf/repos",
        "upstream_bridge": "br-lan",
        "shutdown_timeout": 120,
    }
    converters: dict[str, Any] = {
        "clients": int,
        "router_vcpus": parse_vcpus,
        "router_memory_gib": int,
        "client_vcpus": int,
        "client_memory_gib": int,
        "shared_memory": parse_bool,
        "project_share": str,
        "dnf_cache_share": str,
        "dnf_repos_share": str,
        "upstream_bridge": str,
        "shutdown_timeout": int,
    }
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        fail(m(10119, path, error))
    for line_number, original in enumerate(lines, start=1):
        line = original.split("#", 1)[0].strip()
        if not line:
            continue
        match = re.fullmatch("([a-z][a-z0-9_]*):\\s*(.*?)\\s*", line)
        if not match:
            fail(m(10120, line_number))
        key, value = match.groups()
        if key not in converters:
            fail(m(10121, line_number, key))
        value = value.strip().strip("\"'")
        try:
            result[key] = converters[key](value)
        except ValueError:
            fail(m(10122, key, line_number, value))
    clients = result["clients"]
    if not 1 <= clients <= 512:
        fail(m(10123))
    if result["router_vcpus"] != "auto" and not 1 <= result["router_vcpus"] <= 1024:
        fail(m(10124))
    if not 1 <= result["client_vcpus"] <= 1024:
        fail(m(10125))
    for key in ("router_memory_gib", "client_memory_gib"):
        if not 1 <= result[key] <= 4096:
            fail(m(10126, key))
    if result["upstream_bridge"] in {".", ".."} or not re.fullmatch(
        "[a-zA-Z0-9_.-]{1,15}", result["upstream_bridge"]
    ):
        fail(m(10325))
    if result["shutdown_timeout"] < 1:
        fail(m(10128))
    share_keys = ("project_share", "dnf_cache_share", "dnf_repos_share")
    for key in share_keys:
        value = result[key]
        if (
            not Path(value).is_absolute()
            or os.path.normpath(value) != value
            or value.endswith("\\")
            or value.rstrip() != value
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
        ):
            fail(m(10129, key))
    validate_project(result)
    paths = [os.path.realpath(result[key]) for key in share_keys]
    for index, path in enumerate(paths):
        if path in {"/", "/data"}:
            fail(m(10130, share_keys[index]))
    if len(set(paths)) != len(paths):
        fail(m(10131))
    validate_macs(result)
    return result


def parse_bool(value: str) -> bool:
    """将 value 中的 true/false 文本转换为布尔值，拒绝其他格式。"""
    normalized = value.lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise ValueError("expected true or false")


def parse_vcpus(value: str) -> int | str:
    """将 value 转换为整数 vCPU 数或字符串 auto，范围由配置校验处理。"""
    if value.lower() == "auto":
        return "auto"
    try:
        return int(value)
    except ValueError as error:
        raise ValueError("expected a vCPU count or auto") from error


def vm_names(config: dict[str, Any]) -> list[str]:
    """根据 config 中的客户端数量返回路由器和全部客户端名称。"""
    return [
        "isp",
        "router",
        *(f"client-{index}" for index in range(1, config["clients"] + 1)),
    ]


def validate_project(config: dict[str, Any]) -> None:
    """检查 config 的项目共享目录包含仓库；未指定时使用仓库根目录。"""
    project_share = config.get("project_share", None)
    if not project_share:
        config["project_share"] = REPO_ROOT
        return

    # project_share是挂载点，挂载点中必须包含本项目
    project_share_path = Path(project_share).resolve()
    if project_share_path not in REPO_ROOT.parents and project_share_path != REPO_ROOT:
        fail(m(10138))


def validate_macs(config: dict[str, Any]) -> None:
    """检查 config 指定的虚拟机集合生成的 MAC 地址是否冲突。"""
    addresses = []
    for name in vm_names(config):
        roles = (
            ["wan", "lan"] if name == "router"
            else ["peer", "upstream"] if name == "isp"
            else ["lan"]
        )
        addresses.extend((stable_mac(name, role) for role in roles))
    if len(addresses) != len(set(addresses)):
        fail(m(10139))

def is_number(s):
    try:
        int(s)
    except ValueError:  # Failed
        return False
    else:  # Succeeded
        return True
    
def validate_vm_name(
    name: str, config: dict[str, Any], *, allow_removed: bool = False
) -> str:
    """验证并返回虚拟机名称 name；config 指定可用实例。

    allow_removed 为真时也接受配置中已移除的客户端名称。
    """
    if is_number(name):
        name = f"client-{name}"
    elif name == "r":
        name = "router"

    if not VM_NAME_PATTERN.fullmatch(name):
        fail(m(10140, name))
        
    if name not in vm_names(config):
        if allow_removed and name.startswith("client-"):
            return name
        fail(m(10141, name))
    return name


def target_names(
    target: str, config: dict[str, Any], *, allow_removed: bool = False
) -> list[str]:
    """将 target 展开为虚拟机名称列表；config 和 allow_removed 控制允许的目标。"""
    if target == "all":
        return vm_names(config)
    elif target == "basic":
        return ["isp", "router", "client-1"]
    else:
        return [validate_vm_name(target, config, allow_removed=allow_removed)]


def read_package_list() -> list[str]:
    """读取并验证来宾软件包清单，返回去除注释的包名列表。"""
    try:
        lines = PACKAGE_LIST.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        fail(m(10142, PACKAGE_LIST, error))
    packages = []
    for line_number, original in enumerate(lines, start=1):
        item = original.split("#", 1)[0].strip()
        if not item:
            continue
        if not re.fullmatch("[A-Za-z0-9._+-]+", item):
            fail(m(10143, line_number, item))
        packages.append(item)
    return packages


def shares_for_vm(name: str, config: dict[str, Any]) -> list[HostShare]:
    """按虚拟机 name 的角色返回 config 中的 virtiofs 共享路径、标识和模式。"""
    shares = [
        HostShare(config["dnf_cache_share"], "rlab-dnf-cache", "rw"),
        HostShare(config["dnf_repos_share"], "rlab-dnf-repos", "rw"),
    ]
    if name == "router":
        shares.insert(0, HostShare(config["project_share"], "rlab-project", "ro"))
    return shares


def stable_mac(name: str, role: str) -> str:
    """根据虚拟机 name 和网卡 role 生成并返回稳定的 MAC 地址。"""
    digest = hashlib.sha256(f"router-lab:{name}:{role}".encode()).digest()
    return "52:54:00:" + ":".join((f"{part:02x}" for part in digest[:3]))

def network_index(name: str) -> int:
    """根据虚拟机名称返回对应的网络索引。"""
    if name == "router" or name == "isp":
        raise ValueError(f"network_index only accept client-* names, got {name}")
    index = int(name.split("-", 1)[1])
    if index % 2 == 0:
        return 2
    return 1


def vsock_cid(name: str) -> int:
    if name == "router":
        return 10000
    if name == "isp":
        return 10513
    return 10000 + int(name.split("-", 1)[1])


def ssh_client_directory() -> Path:
    """创建共享客户端 SSH 状态目录，返回其路径。"""
    directory = DEVELOPMENT.joinpath("ssh-client")
    if DEVELOPMENT.is_symlink() or directory.is_symlink():
        fail(m(10145, directory))
    if not directory.exists():
        sudo_user = os.environ.get("SUDO_USER") if os.geteuid() == 0 else None
        user = None
        if sudo_user and sudo_user != "root":
            try:
                user = pwd.getpwnam(sudo_user)
            except KeyError:
                fail(m(10146, sudo_user))
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if user is not None:
            os.chown(directory, user.pw_uid, user.pw_gid)
    if not directory.is_dir():
        fail(m(10147, directory))
    if directory.stat().st_mode & 0o077:
        fail(m(10148, directory))
    return directory


def client_ssh_key(*, create: bool = False) -> tuple[Path, Path, str]:
    """返回共享客户端私钥路径、公钥路径及公钥内容；create 允许创建默认密钥对。"""
    private_override = os.environ.get("ROUTER_LAB_SSH_PRIVATE_KEY")
    public_override = os.environ.get("ROUTER_LAB_SSH_PUBLIC_KEY")
    default_private = DEVELOPMENT.joinpath("ssh-client", "id_ed25519")
    private = (
        Path(private_override) if private_override is not None else default_private
    )
    public = (
        Path(public_override) if public_override is not None else Path(f"{private}.pub")
    )
    if private.resolve().is_relative_to(DEVELOPMENT.joinpath("ssh-hostkeys").resolve()):
        fail(m(10149))
    if private_override is None and public_override is None:
        directory = ssh_client_directory()
        descriptor = os.open(
            directory.joinpath(".keygen.lock"),
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
        )
        try:
            if os.geteuid() == 0:
                owner = directory.stat()
                os.fchown(descriptor, owner.st_uid, owner.st_gid)
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            if private.is_symlink() or public.is_symlink():
                fail(m(10150))
            if private.exists() != public.exists():
                fail(m(10151, private, public))
            if not private.exists():
                if not create:
                    fail(m(10152, private))
                command(
                    [
                        "ssh-keygen",
                        "-q",
                        "-t",
                        "ed25519",
                        "-N",
                        "",
                        "-C",
                        "router-lab-client",
                        "-f",
                        str(private),
                    ]
                )
                if os.geteuid() == 0:
                    owner = directory.stat()
                    os.chown(private, owner.st_uid, owner.st_gid)
                    os.chown(public, owner.st_uid, owner.st_gid)
        finally:
            os.close(descriptor)
    if not private.is_file():
        fail(m(10153, private))
    if not public.is_file():
        fail(m(10154, public))
    command(["ssh-keygen", "-lf", str(public)], capture=True)
    try:
        content = public.read_text(encoding="utf-8").strip()
    except OSError as error:
        fail(m(10155, public, error))
    if not content.startswith("ssh-ed25519 "):
        fail(m(10156))
    if private_override is None and public_override is None:
        derived = command(
            ["ssh-keygen", "-y", "-P", "", "-f", str(private)], capture=True
        ).stdout.strip()
        if derived.split()[:2] != content.split()[:2]:
            fail(m(10157, private))
    return (private, public, content)


def shared_host_key() -> tuple[str, str]:
    """创建或读取所有来宾共享的服务器身份密钥，返回私钥和公钥内容。"""
    key_dir = DEVELOPMENT.joinpath("ssh-hostkeys")
    if DEVELOPMENT.is_symlink() or key_dir.parent.is_symlink() or key_dir.is_symlink():
        fail(m(10158, key_dir))
    key_dir.mkdir(mode=448, parents=True, exist_ok=True)
    key_dir.chmod(448)
    private = key_dir.joinpath("ssh_host_ed25519_key")
    public = Path(f"{private}.pub")
    if private.is_symlink() or public.is_symlink():
        fail(m(10159))
    if private.exists() != public.exists():
        fail(m(10160, private, public))
    if not private.exists():
        command(
            [
                "ssh-keygen",
                "-q",
                "-t",
                "ed25519",
                "-N",
                "",
                "-C",
                "router-lab-host",
                "-f",
                str(private),
            ]
        )
    private.chmod(384)
    public.chmod(420)
    public_key = public.read_text(encoding="utf-8")
    derived = command(
        ["ssh-keygen", "-y", "-P", "", "-f", str(private)], capture=True
    ).stdout.strip()
    if (
        not public_key.startswith("ssh-ed25519 ")
        or derived.split()[:2] != public_key.split()[:2]
    ):
        fail(m(10161, private))
    return (private.read_text(encoding="utf-8"), public_key)
