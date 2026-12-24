import ast
from pathlib import Path

import yaml

if __package__:
    from .supports.output import info
    from .supports.translation import m
else:
    from supports.output import info
    from supports.translation import m


def referenced_ids(code_root: Path) -> set[str]:
    """读取 Python 代码中 m() 使用的静态消息 ID。"""
    used: set[str] = set()
    for path in sorted(code_root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (
                isinstance(func, ast.Name) and func.id == "m"
                or isinstance(func, ast.Attribute) and func.attr == "m"
            ):
                continue
            if (
                not node.args
                or not isinstance(node.args[0], ast.Constant)
                or type(node.args[0].value) is not int
            ):
                raise ValueError(f"{path}:{node.lineno}: message ID must be a literal integer")
            used.add(str(node.args[0].value))
    return used


def unused_ids(strings_path: Path, code_root: Path) -> list[int]:
    """比较翻译文件和代码引用，返回未使用的消息 ID。"""
    definitions = yaml.safe_load(strings_path.read_text(encoding="utf-8"))
    if not isinstance(definitions, dict) or not all(
        type(code) is int for code in definitions
    ):
        raise ValueError(f"invalid translation IDs in {strings_path}")
    used = referenced_ids(code_root)
    return sorted(code for code in definitions if str(code) not in used)


def main() -> None:
    scripts = Path(__file__).resolve().parent
    unused = unused_ids(scripts.joinpath("supports", "strings.yaml"), scripts)
    if unused:
        info(m(10301))
        for code in unused:
            info(str(code))
    else:
        info(m(10302))


if __name__ == "__main__":
    main()
