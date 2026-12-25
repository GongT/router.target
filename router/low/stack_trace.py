from pathlib import Path
import sys
import os
import traceback
from .paths import MY_REPO_DIR
from types import TracebackType

from typing_extensions import TypedDict
from .output import writeln, write
from .translate import _


DEFAULT_COLORIZE = sys.stderr.isatty()
if DEFAULT_COLORIZE:
    if "NO_COLOR" in os.environ:
        DEFAULT_COLORIZE = False  # pyright: ignore[reportConstantRedefinition]

class frame(TypedDict):
    url: str | None
    kind: int

    display: str
    name: str  # function name
    code: str


class counter(TypedDict):
    file: int
    func: int


def format_stack_summary(
    tb_summary: traceback.StackSummary, *, colorize: bool = DEFAULT_COLORIZE
) -> list[str]:
    results: list[str] = []
    if not colorize:
        for frame in tb_summary:
            file = Path(frame.filename)
            file = file.resolve().as_posix() if file.exists() else frame.filename
            if frame.lineno:
                file += f":{frame.lineno}"
                if frame.colno:
                    file += f":{frame.colno}"

            results.append(f'  File "{file}", in {frame.name}')
        return results

    width = counter(file=0, func=0)
    frames: list[frame] = []
    for frame in tb_summary:
        file = Path(frame.filename)
        if file.exists():
            file = file.resolve()
            url = "file://" + file.as_posix()
            if MY_REPO_DIR in file.parents:
                kind = 1  # 本项目文件
            else:
                kind = 2  # 依赖、标准库文件
        else:
            kind = 0  # 特殊帧，可能是C语言
            url = None

        display = file.name
        if frame.lineno:
            display += f":{frame.lineno}"
            if url:
                url += f"#L{frame.lineno}"
            if frame.colno:
                display += f":{frame.colno+1}"
                if url:
                    url += f",{frame.colno+1}"

        width["file"] = max(width["file"], len(display))
        width["func"] = max(width["func"], len(frame.name))
        frames.append(
            {
                "url": url,
                "display": display,
                "name": frame.name,
                "code": frame.line or "",
                "kind": kind,
            }
        )

    for frame in frames:
        hlink = f"\x1b]8;;{frame['url']}\x1b\\{frame['display']}\x1b]8;;\x1b\\"
        if frame["kind"] == 0:  # 特殊帧
            color_start = "\x1b[2;3m"
            color_middle = ""
            color_close = "\x1b[0m"
        elif frame["kind"] == 1:  # 本项目文件
            color_start = "\x1b[38;5;10;1m"
            color_middle = "\x1b[0m"
            color_close = ""
        else:  # 依赖、标准库文件
            color_start = "\x1b[38;5;237m"
            color_middle = "\x1b[0m"
            color_close = ""

        results.append(
            "  %s%-*s%s  » %s%s%s \u2502 \x1b[2m%s\x1b[0m"
            % (
                color_start,
                width["func"],
                frame["name"],
                color_middle,
                hlink,
                " " * (width["file"] - len(frame["display"])),
                color_close,
                frame["code"],
            )
        )

    return results


def format_exception(
    exc_type: type[BaseException],
    exc_value: BaseException | None,
    exc_tb: TracebackType | None,
    *,
    colorize: bool = DEFAULT_COLORIZE,
    show_group: bool = True,
) -> str:
    tb_summary = traceback.extract_tb(exc_tb)
    if colorize:
        exception_list = traceback.format_exception_only(
            exc_type, exc_value, show_group=show_group, colorize=True
        )
        stack_list = format_stack_summary(tb_summary, colorize=True)
        return "".join(exception_list) + "\n".join(stack_list)
    else:
        exception_list = traceback.format_exception(exc_type, exc_value, exc_tb)
        return "".join(exception_list)


def print_exception(
    exc_type, exc_value, exc_tb, *, colorize: bool = DEFAULT_COLORIZE, show_group: bool = True
):
    formatted_exception = format_exception(
        exc_type, exc_value, exc_tb, colorize=colorize, show_group=show_group
    )
    writeln(
        formatted_exception,
    )


def _global_print(exc_type, exc_value, exc_tb):
    writeln("", flush=False)
    write(f"\x1b[48;5;9;5;1m {_("Unhandled Exception")} \x1b[0m 💥 ", flush=False)
    writeln(format_exception(exc_type, exc_value, exc_tb), flush=False)
    writeln("")


if DEFAULT_COLORIZE:
    sys.excepthook = _global_print
