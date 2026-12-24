import subprocess
import sys


def main() -> None:
    """运行项目的 basedpyright 类型检查，并在失败时以相同状态码退出。"""
    print("\x1bc", end="", flush=True, file=sys.stderr)
    r = subprocess.run([sys.executable, "-m", "basedpyright", "scripts", "router"])
    if r.returncode != 0:
        sys.exit(r.returncode)
