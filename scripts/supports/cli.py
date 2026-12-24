from __future__ import annotations

import argparse
import sys
from contextlib import nullcontext
from typing import Sequence

from .misc import prepare_environment

from .common import *
from .config import *
from .constants import *
from .rootfs import *
from .network import *
from .translation import m
from .virtualization import *

"router-lab 命令行入口。"


class LabApplication:
    """解析 router-lab 参数并调度各功能管理器。"""

    def __init__(self) -> None:
        """初始化尚未创建的命令行参数解析器。"""
        self.parser: argparse.ArgumentParser | None = None

    def parser_instance(self) -> argparse.ArgumentParser:
        """返回缓存的参数解析器；首次调用时构造。"""
        if self.parser is None:
            self.parser = build_parser()
        return self.parser

    def run(self, argv: Sequence[str] | None = None) -> int:
        """执行参数 argv 对应的操作；省略 argv 时使用进程参数，返回退出码。"""
        return main(argv)


def configured_vm_targets() -> list[str]:
    """返回帮助信息中的可用虚拟机目标；配置无效时返回通用目标。"""
    try:
        return ["all", *vm_names(parse_config())]
    except LabError:
        return [
            "all",
            "isp",
            "dev-router",
            "client-N (N is configured in scripts/config.yaml)",
        ]


def add_vm_target_argument(
    parser: argparse.ArgumentParser,
    targets: Sequence[str],
    *,
    allow_all: bool = True,
    optional: bool = False,
    allow_removed: bool = False,
) -> None:
    """为 parser 添加虚拟机目标参数，targets 提供帮助中显示的名称。

    allow_all 控制是否显示 all；optional 使参数默认取 all；
    allow_removed 在帮助中说明删除操作允许已移除的客户端。
    """
    available = (
        targets if allow_all else [target for target in targets if target != "all"]
    )
    help_text = m(10025, ", ".join(available))
    if allow_removed:
        help_text += m(10026)
    if optional:
        help_text += m(10027)
        parser.add_argument(
            "target", nargs="?", default="all", metavar="TARGET", help=help_text
        )
    else:
        parser.add_argument("target", metavar="TARGET", help=help_text)
    parser.add_argument("--verbose", "-v", action="store_true", help=m(10070))

def build_parser() -> argparse.ArgumentParser:
    """构造并返回包含所有子命令的参数解析器。"""
    parser = argparse.ArgumentParser(prog="router-lab", description=m(10000))
    commands = parser.add_subparsers(dest="area", required=True)
    vm_targets = configured_vm_targets()
    rootfs = commands.add_parser("rootfs", help=m(10001))
    rootfs_commands = rootfs.add_subparsers(dest="action", required=True)
    rootfs_commands.add_parser("build", help=m(10002))
    rootfs_commands.add_parser("status", help=m(10005))
    prepare = commands.add_parser("prepare", help=m(10040))
    # prepare command does not have subcommands, it just prepares the environment
    network = commands.add_parser("network", help=m(10006))
    network_commands = network.add_subparsers(dest="action", required=True)
    for action, help_text in (
        ("up", m(10007)),
        ("down", m(10008)),
        ("status", m(10009)),
    ):
        link = network_commands.add_parser(action, help=help_text)
        add_vm_target_argument(
            link, [target for target in vm_targets if target != "isp"],
            optional=action == "status",
        )
        link.add_argument("--interface", choices=("lan", "wan"), help=m(10309))
    isp = commands.add_parser("isp", help=m(10327))
    isp_commands = isp.add_subparsers(dest="action", required=True)
    mode = isp_commands.add_parser("mode", help=m(10328))
    mode.add_argument("mode", choices=("ppp",), help=m(10329))
    vm = commands.add_parser("vm", help=m(10010))
    vm_commands = vm.add_subparsers(dest="action", required=True)
    create = vm_commands.add_parser("create", help=m(10011))
    add_vm_target_argument(create, vm_targets)
    recreate = vm_commands.add_parser("recreate", help=m(10037))
    add_vm_target_argument(recreate, vm_targets)
    delete = vm_commands.add_parser("delete", help=m(10012))
    add_vm_target_argument(delete, vm_targets, allow_removed=True)
    delete.add_argument("--delete-data", action="store_true", help=m(10013))
    delete.add_argument("--yes", action="store_true", help=m(10014))
    delete.add_argument("--stop", action="store_true", help=m(10039))
    start = vm_commands.add_parser("start", help=m(10015))
    add_vm_target_argument(start, vm_targets)
    stop = vm_commands.add_parser("stop", help=m(10016))
    add_vm_target_argument(stop, vm_targets)
    status = vm_commands.add_parser("status", help=m(10017))
    add_vm_target_argument(status, vm_targets, optional=True)
    console = vm_commands.add_parser("console", help=m(10018))
    add_vm_target_argument(console, vm_targets, allow_all=False)
    ssh = vm_commands.add_parser("ssh", help=m(10019))
    add_vm_target_argument(ssh, vm_targets, allow_all=False)
    ssh.add_argument("--identity", help=m(10036))
    ssh.add_argument("remote_command", nargs="*", metavar="COMMAND", help=m(10069))
    return parser


def split_ssh_command(arguments: Sequence[str]) -> tuple[list[str], list[str]]:
    """分离 vm ssh 的本地参数及远程命令；其他命令的 arguments 保持不变。"""
    values = list(arguments)
    if values[:2] != ["vm", "ssh"]:
        return values, []

    separator = next((i for i in range(2, len(values)) if values[i] == "--"), None)
    end = separator if separator is not None else len(values)
    target_seen = False
    index = 2
    while index < end:
        value = values[index]
        option, equals, _ = value.partition("=")
        if (
            option.startswith("--")
            and len(option) > 2
            and "--identity".startswith(option)
        ):
            index += 1 if equals else 2
            continue
        if value.startswith("-") and value != "-":
            index += 1
            continue
        if target_seen:
            return values[:index], values[index:]
        target_seen = True
        index += 1

    if separator is not None and target_seen:
        return values[:separator], values[separator + 1 :]
    return values, []


def main(argv: Sequence[str] | None = None) -> int:
    """解析并执行 argv 指定的命令；省略 argv 时使用进程参数，返回退出码。"""
    parser = build_parser()
    arguments, remote_command = split_ssh_command(
        sys.argv[1:] if argv is None else argv
    )
    args = parser.parse_args(arguments)
    if args.area == "vm" and args.action == "ssh":
        args.remote_command.extend(remote_command)
    try:
        config = parse_config()
        if (
            args.area == "vm"
            and args.action in {"console", "ssh"}
            and (args.target == "all")
        ):
            fail(m(10028, args.action))
        mutating = args.area == "network" and args.action in {"up", "down"}
        mutating |= args.area == "isp"
        mutating |= args.area == "rootfs" and args.action == "build"
        mutating |= args.area == "vm" and args.action in {
            "create",
            "recreate",
            "delete",
            "start",
            "stop",
        }
        if mutating:
            require_root()
        if args.area == "rootfs" and args.action == "build":
            enter_private_mount_namespace(sys.argv[1:] if argv is None else argv)
        with operation_lock() if mutating else nullcontext():
            if args.area == "prepare":
                prepare_environment(config)
            elif args.area == "rootfs":
                if args.action == "build":
                    build_rootfs(config)
                else:
                    rootfs_status()
            elif args.area == "network":
                names = target_names(args.target, config)
                if args.target == "all":
                    names = [name for name in names if name != "isp"]
                set_vm_links(
                    names,
                    config,
                    args.interface,
                    None if args.action == "status" else args.action,
                )
            elif args.area == "isp":
                ensure_managed_domain("isp")
                root = VM_ROOTS.joinpath("isp")
                check_subvolume(root)
                target = instance_path(root, f"etc/systemd/system/isp-{args.mode}.target")
                if not target.is_file():
                    fail(m(10330, target))
                command(["systemctl", "--root", str(root), "set-default", target.name])
                info(m(10331, args.mode))
            elif args.area == "vm":
                if args.action == "status":
                    names = (
                        vm_names(config)
                        if args.target == "all"
                        else target_names(args.target, config)
                    )
                    vm_status(names)
                elif args.action in {
                    "create",
                    "recreate",
                    "delete",
                    "start",
                    "stop",
                    "console",
                    "ssh",
                }:
                    allow_removed = args.action == "delete"
                    names = target_names(
                        args.target, config, allow_removed=allow_removed
                    )
                    if args.action == "create":
                        for index, name in enumerate(names, start=1):
                            progress(m(10030, index, len(names), name))
                            vm_create(name, config)
                    elif args.action == "recreate":
                        for index, name in enumerate(names, start=1):
                            progress(m(10031, index, len(names), name))
                            vm_delete(name, config, delete_data=True, confirmed=True)
                            progress(m(10030, index, len(names), name))
                            vm_create(name, config)
                    elif args.action == "delete":
                        if args.delete_data and (not args.yes):
                            fail(m(10029))
                        for index, name in enumerate(names, start=1):
                            progress(m(10031, index, len(names), name))
                            vm_delete(
                                name, config, delete_data=args.delete_data, confirmed=args.yes, stop=args.stop
                            )
                    elif args.action == "start":
                        start_vms(names, config)
                    elif args.action == "stop":
                        errors = []
                        for index, name in enumerate(names, start=1):
                            progress(m(10032, index, len(names), name))
                            try:
                                stop_vm(name, config)
                            except (LabError, OSError) as error:
                                errors.append(m(10033, name, error))
                        if errors:
                            fail(m(10034, "; ".join(errors)))
                    elif args.action == "console":
                        vm_console(names[0])
                    elif args.action == "ssh":
                        ssh_vm(names[0], config, args.identity, args.remote_command)
        return 0
    except Exception as error:
        print_error(error)
        return 1
