import sys
from typing import Any, LiteralString
import shlex
from .translate import _


def print(*values: Any, sep: str = " ", end: str = "", flush: bool = True) -> None:
    __builtins__.print(*values, sep=sep, end=end, file=sys.stderr, flush=flush)


def println(*values: Any, sep: str = " ", flush: bool = True) -> None:
    __builtins__.print(*values, sep=sep, end="\n", file=sys.stderr, flush=flush)


def write(msg: str | bytes, flush: bool = True) -> None:
    if isinstance(msg, bytes):
        sys.stderr.buffer.write(msg)
    else:
        sys.stderr.write(msg)
    if flush:
        sys.stderr.flush()


def writeln(msg: str | bytes, flush: bool = True) -> None:
    if isinstance(msg, bytes):
        sys.stderr.buffer.write(msg)
        if not msg.endswith(b"\n"):
            sys.stderr.buffer.write(b"\n")
    else:
        sys.stderr.write(msg)
        if not msg.endswith("\n"):
            sys.stderr.write("\n")
    if flush:
        sys.stderr.flush()


def info(fmt: LiteralString, *args: Any, **kwargs: Any) -> None:
    message = _(fmt).format(*args, **kwargs)
    writeln(f"[INFO] {message}")


def error(fmt: LiteralString, *args: Any, **kwargs: Any) -> None:
    message = _(fmt).format(*args, **kwargs)
    writeln(f"[ERROR] {message}")


def debug(fmt: LiteralString, *args: Any, **kwargs: Any) -> None:
    message = _(fmt).format(*args, **kwargs)
    writeln(f"[DEBUG] {message}")


def warn(fmt: LiteralString, *args: Any, **kwargs: Any) -> None:
    message = _(fmt).format(*args, **kwargs)
    writeln(f"[WARN] {message}")


def escape_commands(args: list[str]) -> str:
    return " ".join([shlex.quote(arg) for arg in args])
