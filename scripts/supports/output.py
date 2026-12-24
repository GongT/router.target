import sys


def info(message: str) -> None:
    """将已本地化的普通信息立即写入标准错误。"""
    print(message, file=sys.stderr, flush=True)
