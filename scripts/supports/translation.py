import argparse
import gettext
import os
from pathlib import Path
from typing import Any

import yaml

from .output import info

__TRANSLATIONS = {
    "options": "选项",
    "positional arguments": "位置参数",
    "show this help message and exit": "显示此帮助信息并退出",
    "usage: ": "用法: ",
    "%(heading)s:": "%(heading)s:",
    "the following arguments are required: %s": "以下参数是必需的: %s",
    "%(prog)s: error: %(message)s\n": "%(prog)s: 错误: %(message)s\n"
}

# 快速替换文本函数，不走 gettext 翻译机制
if os.environ.get("LANG", "").lower().startswith("zh"):

    def t(text: str) -> str:
        """返回 text 的中文界面翻译；缺少翻译时报告并返回原文。"""
        if text in __TRANSLATIONS:
            return __TRANSLATIONS[text]
        info(m(10304, text))
        return text

else:

    def t(text: str) -> str:
        """在非中文环境返回未修改的界面文本 text。"""
        return text


requested_lang = os.environ.get("LANG", "en").split("_")[0].split("-")[0]
lang = requested_lang if requested_lang in ["en", "zh"] else "en"

defs = yaml.safe_load(
    Path(__file__).parent.joinpath("strings.yaml").read_text(encoding="utf-8")
)

__MESSAGES: dict[int, str] = {}
for code, translations in defs.items():
    __MESSAGES[code] = translations[lang]


def m(code: int, *args: Any, **kwargs: Any) -> str:
    """按 code 返回当前语言的消息，并使用 args 和 kwargs 格式化占位符。"""
    r = __MESSAGES.get(code, None)
    if r is None:
        return f"{{missing string for code {code}}}"
    return r.format(*args, **kwargs) if args or kwargs else r


if requested_lang != lang:
    info(m(10305, requested_lang))

gettext.gettext = t
argparse._ = t

__all__ = ["t", "m", "lang"]
