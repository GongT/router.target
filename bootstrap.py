#!/usr/bin/env python3

# bootstrap 脚本，用于初始化环境和安装依赖，然后启动python执行真正的安装程序
# 此文件本身以系统python3解释器运行，无法使用虚拟环境中的依赖
# 将会尽快安装所需依赖，然后用新的python解释器启动 router/installer/main.py

from pathlib import Path
import os
import sys
from router.installer.early.prepare import prepare_installer_environment
from router.installer.early.prepare import environment_check
from router.low.paths import SYSTEM_INSTALL_PATH

environment_check()
python = sys.executable

if SYSTEM_INSTALL_PATH not in Path(sys.prefix).parents:
    python = prepare_installer_environment()


entry = Path(__file__).parent.joinpath("router", "installer", "main.py")

os.execv(python, ["python", entry.as_posix()])

raise RuntimeError(
    _("Failed system call {0}").format("execv")
)  # pyright: ignore[reportUnreachable]
