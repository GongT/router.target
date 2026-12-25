#!/usr/bin/env python3

import os
import subprocess
from pathlib import Path

DOMAIN = "router_target"
LANGUAGES = ["zh"]
root = Path(__file__).resolve().parent.parent

env = os.environ.copy()
env["LANG"] = "C.UTF-8"


def run(command: list[str], *, cwd: Path) -> None:
    subprocess.run(command, cwd=cwd, env=env, check=True)


def extract() -> None:

    print("正在从所有 Python 文件中提取字符串...")

    python_files = sorted(
        path.relative_to(root).as_posix()
        for path in root.joinpath("router").rglob("*.py")
    )
    subprocess.run(
        [
            "xgettext",
            "--files-from=-",
            "--language=Python",
            "--no-wrap",
            "--keyword=_",
            "--keyword=info",
            "--keyword=error",
            "--keyword=debug",
            "--keyword=warn",
            "--from-code=utf-8",
            "-o",
            "locales/i18n.pot",
        ],
        cwd=root,
        env=env,
        input="\n".join(python_files) + "\n",
        text=True,
        check=True,
    )


def update() -> None:
    print("更新翻译文件...")
    for lang_name in LANGUAGES:
        po_file = root / "locales" / lang_name / "LC_MESSAGES" / f"{DOMAIN}.po"

        if not po_file.is_file():
            print(f"  - 初始化 {lang_name}")
            po_file.parent.mkdir(parents=True, exist_ok=True)
            run(
                [
                    "msginit",
                    f"--locale={lang_name}.UTF-8",
                    "--input=locales/i18n.pot",
                    f"--output={po_file.relative_to(root)}",
                    "--no-translator",
                ],
                cwd=root,
            )
        else:
            print(f"  - 合并更新 {lang_name}")
            run(
                [
                    "msgmerge",
                    "--update",
                    "--backup=none",
                    str(po_file.relative_to(root)),
                    "locales/i18n.pot",
                ],
                cwd=root,
            )


def compile() -> None:
    print(f"正在编译 mo 文件...")
    for lang_name in LANGUAGES:
        po_file = root / "locales" / lang_name / "LC_MESSAGES" / f"{DOMAIN}.po"
        mo_file = root / "locales" / lang_name / "LC_MESSAGES" / f"{DOMAIN}.mo"

        run(
            [
                "msgfmt",
                str(po_file.relative_to(root)),
                "-o",
                str(mo_file.relative_to(root)),
            ],
            cwd=root,
        )


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--compile-only", action="store_true")

    args = parser.parse_args()
    if not args.compile_only:
        extract()
        update()
    compile()
    print("✅ 操作完成！")


if __name__ == "__main__":
    main()
