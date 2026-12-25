import subprocess
from typing import Literal, overload

from .translate import _
from .output import debug, error, warn, escape_commands, writeln


@overload
def capture(
    command: list[str],
    *,
    check: bool,
    mute: bool,
    input: str | bytes | None,
    text: Literal[True] | None
) -> str: ...
@overload
def capture(
    command: list[str],
    *,
    check: bool,
    mute: bool,
    input: str | bytes | None,
    text: Literal[False]
) -> bytes: ...
def capture(
    command: list[str],
    *,
    check: bool = True,
    mute: bool = False,
    input: str | bytes | None = None,
    text: bool | None = True
) -> str | bytes:
    """
    运行一个程序，主要目的是获取它的输出结果
    * stdout作为字符串返回
    * stderr直接输出（除非 mute 为 True）
    * 如果 check 为 False，则即使命令返回非零状态码也返回输出结果
    * text 默认为 True，返回字符串；为 False 时返回bytes
    """

    debug("Spawn command: {0}", escape_commands(command))
    try:
        r = subprocess.run(
            command,
            check=check,
            input=input,
            stdout=subprocess.PIPE,
            stderr=(
                subprocess.DEVNULL if mute else None
            ),  # None = inherit from parent (usually sys.stderr)
        )
        if r.returncode != 0:
            warn("Command returned with non-zero exit status: {0}", r.returncode)
        return r.stdout.decode() if text else r.stdout
    except subprocess.CalledProcessError as e:  # 只有check=True时才会捕获到异常
        warn("Command returned with non-zero exit status: {0}", e.returncode)
        raise
    except:
        error("Process startup failed: {0}", escape_commands(command))
        raise


def result(command: list[str], *, input: str | bytes | None, mute: bool = False) -> int:
    """
    运行一个命令，返回它的返回值
    mute: 丢弃所有输出，默认只丢弃stdout
    """
    debug("Spawn command: {0}", escape_commands(command))
    try:
        r = subprocess.run(
            command,
            check=False,
            input=input,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL if mute else None,
        )  # None = inherit from parent (usually sys.stderr)
        return r.returncode
    except:
        error("Process startup failed: {0}", escape_commands(command))
        raise


def run(command: list[str], *, input: str | bytes | None = None):
    """
    运行一个命令；缓冲输出，失败时显示，然后抛出异常；成功时什么也不做
    """
    debug("Spawn command: {0}", escape_commands(command))
    try:
        subprocess.run(
            command,
            check=True,
            input=input,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except subprocess.CalledProcessError as e:
        writeln("\n *** " + _("Program Output") + " ***", flush=False)
        writeln(e.stdout)
        raise e
    except:
        error("Process startup failed: {0}", escape_commands(command))
        raise
