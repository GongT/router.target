from __future__ import annotations

import fcntl
import grp
import json
import os
import pwd
import re
import shlex
import shutil
import subprocess
import sys
import traceback
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, Sequence

from .constants import *
from .output import info
from .translation import m

"通用主机能力：命令、锁、JSON、挂载和 QEMU 访问控制。"


class LabError(RuntimeError):
    """路由实验室命令中可预期的错误。"""


@dataclass(frozen=True)
class HostShare:
    """主机共享目录；path 是路径，tag 是 virtiofs 标识，mode 是 ro/rw。"""

    path: str
    tag: str
    mode: str


def fail(message: str) -> NoReturn:
    """以 message 为错误信息抛出 LabError。"""
    raise LabError(message)


def progress(message: str) -> None:
    """将已本地化的进度信息 message 立即写入标准错误。"""
    info(f"router-lab: {message}")


def print_error(error: Exception) -> None:
    """将错误信息 error 写入标准错误。"""
    traceback.print_exception(type(error), error, error.__traceback__, file=sys.stderr)
    info(str(error))


def command(
    args: Sequence[str],
    *,
    input_text: str | None = None,
    capture: bool = False,
    check: bool = True,
    keep_lang: bool = False,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """运行外部命令并返回 CompletedProcess。

    args 是命令及参数；capture 控制捕获输出；input_text 是标准输入；
    check 为真时，非零退出码会引发 LabError。
    env 额外环境变量字典。
    capture 设为True时，会捕获命令的标准输出和标准错误并返回。默认为False，直接桥接输出到终端。
    keep_lang 在capture为True时有效，设为True可保留当前语言环境，设为False则强制覆盖LANG为C。
    
    """
    

    environment = os.environ.copy()
    if capture:
        if not keep_lang:
            environment['LANG'] = 'C.UTF-8'
    elif keep_lang:
        fail(m(10321))
            
    if env:
        environment.update(env)

    try:
        result = subprocess.run(
            list(args),
            input=input_text,
            text=True,
            capture_output=capture,
            check=False,
            env=environment,
        )
    except FileNotFoundError:
        fail(m(10100, args[0]))
    if check and result.returncode:
        detail = result.stderr.strip() if capture and result.stderr else ""
        suffix = f": {detail}" if detail else ""
        fail(m(10101, result.returncode, shlex.join(args), suffix))
    return result


def require_commands(names: Sequence[str]) -> None:
    """检查 names 中的命令是否均可在 PATH 中找到，否则抛出错误。"""
    missing = [name for name in names if shutil.which(name) is None]
    if missing:
        fail(m(10102, ', '.join(missing)))


def require_root() -> None:
    """检查进程是否以 root 运行，否则抛出错误。"""
    if os.geteuid() != 0:
        fail(m(10103))


def enter_private_mount_namespace(arguments: Sequence[str]) -> None:
    """用 arguments 重新执行 CLI，进入私有挂载命名空间；已进入时直接返回。"""
    if os.environ.get(PRIVATE_MOUNT_NAMESPACE_ENV) == "1":
        return
    unshare = shutil.which("unshare")
    if unshare is None:
        fail(m(10104))
    environment = os.environ.copy()
    environment[PRIVATE_MOUNT_NAMESPACE_ENV] = "1"
    invocation = [
        unshare,
        "--mount",
        "--propagation",
        "private",
        "--",
        sys.executable,
        str(SCRIPT_DIR.joinpath("lab.py")),
        *arguments,
    ]
    try:
        os.execvpe(unshare, invocation, environment)
    except OSError as error:
        fail(m(10105, error))
    except:
        fail(m(10106))


def runtime_dir() -> None:
    """创建或检查私有运行时目录，并设置访问权限。"""
    if RUN_DIR.is_symlink():
        fail(m(10107, RUN_DIR))
    RUN_DIR.mkdir(mode=448, parents=True, exist_ok=True)
    RUN_DIR.chmod(448)


def operation_lock():
    """获取非阻塞操作锁，返回退出时解锁并关闭描述符的上下文管理器。"""
    runtime_dir()
    lock_path = RUN_DIR.joinpath("operation.lock")
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 384)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        fail(m(10108))

    class Lock:
        """持有操作锁，离开上下文时释放。"""

        def __enter__(self) -> None:
            """进入已持有的锁上下文。"""
            return None

        def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
            """释放锁；exc_type、exc 和 traceback 描述上下文中的异常。"""
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    return Lock()


def atomic_json(path: Path, value: Any) -> None:
    """将 value 序列化为 JSON，以原子替换方式写入 path。"""
    path.parent.mkdir(mode=448, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(value, file, indent=2, sort_keys=True)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, 384)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_json(path: Path) -> dict[str, Any]:
    """读取 path 中的 JSON 对象并返回；文件不存在时返回空字典。"""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as error:
        fail(m(10109, path, error))
    if not isinstance(value, dict):
        fail(m(10110, path))
    return value


def mount_targets_below(path: Path) -> list[str]:
    """返回 path 自身及其子目录中的挂载点，按路径深度由深到浅排序。"""
    if path.is_symlink():
        fail(m(10111, path))
    target = os.path.realpath(path)
    prefix = target.rstrip("/") + "/"
    try:
        lines = Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines()
    except OSError as error:
        fail(m(10112, error))
    targets = []
    for line in reversed(lines):
        mount_target = os.path.realpath(
            line.split(" - ", 1)[0].split()[4].replace("\\040", " ")
        )
        if mount_target == target or mount_target.startswith(prefix):
            targets.append(mount_target)
    return sorted(targets, key=lambda item: item.count("/"), reverse=True)


def has_mounts_below(path: Path) -> bool:
    """检查 path 自身或其子目录是否有挂载点，返回检查结果。"""
    return bool(mount_targets_below(path))


qemu_id: tuple[int, int] | None = None


def qemu_identity() -> tuple[int, int] | None:
    global qemu_id
    if qemu_id is not None:
        return qemu_id
    """返回 libvirt QEMU 的用户和组 ID；用户不存在时返回 None。"""
    values: dict[str, str] = {}
    config_path = Path("/etc/libvirt/qemu.conf")
    if config_path.exists():
        for line in config_path.read_text(encoding="utf-8").splitlines():
            match = re.match(
                "^\\s*(user|group)\\s*=\\s*['\\\"]([^'\\\"]+)['\\\"]", line
            )
            if match:
                values[match.group(1)] = match.group(2)
    user_name = values.get("user", "qemu")
    try:
        user = pwd.getpwnam(user_name)
    except KeyError:
        return None
    try:
        group_id = (
            grp.getgrnam(values.get("group", "")).gr_gid
            if values.get("group")
            else user.pw_gid
        )
    except KeyError:
        fail(m(10113, values['group']))
    qemu_id = (user.pw_uid, group_id)
    return qemu_id


def set_storage_access(
    path: Path, mode: int, identity: tuple[int, int] | None = None
) -> None:
    """设置 path 的权限 mode；指定 identity 时目录归 root，文件归 QEMU，组均使用其组 ID。"""
    path.chmod(mode)
    if identity:
        os.chown(path, 0 if path.is_dir() else identity[0], identity[1])


def prepare_storage_directories() -> tuple[int, int] | None:
    """准备开发目录及其存储子目录，返回 QEMU 用户和组 ID 或 None。"""
    if DEVELOPMENT.is_symlink():
        fail(m(10114, DEVELOPMENT))
    DEVELOPMENT.mkdir(mode=457, parents=True, exist_ok=True)
    identity = qemu_identity()
    set_storage_access(DEVELOPMENT, 457, identity)
    for directory in ("roots", "boot"):
        DEVELOPMENT.joinpath(directory).mkdir(mode=457, exist_ok=True)
        if DEVELOPMENT.joinpath(directory).is_symlink():
            fail(m(10115, DEVELOPMENT.joinpath(directory)))
        set_storage_access(DEVELOPMENT.joinpath(directory), 457, identity)
    return identity


def qemu_can_access(path: Path, *, writable: bool = False) -> None:
    """检查 QEMU 用户能否读取 path；writable 为真时还要求写入权限。

    无法确定 QEMU 用户或找不到 runuser 时跳过检查。
    """
    identity = qemu_identity()
    if not identity:
        return
    try:
        user = pwd.getpwuid(identity[0])
    except KeyError:
        fail(m(10116, identity[0]))
    try:
        group = grp.getgrgid(identity[1])
    except KeyError:
        fail(m(10117, identity[1]))
    if shutil.which("runuser"):
        access_tests = ["-r", "-w"] if writable else ["-r"]
        if path.is_dir():
            access_tests.append("-x")
        for access in access_tests:
            result = command(
                [
                    "runuser",
                    "-u",
                    user.pw_name,
                    "-g",
                    group.gr_name,
                    "--",
                    "test",
                    access,
                    str(path),
                ],
                check=False,
                capture=True,
            )
            if result.returncode:
                action = {"-r": m(10249), "-w": m(10250), "-x": m(10251)}[access]
                fail(m(10118, user.pw_name, action, path))
