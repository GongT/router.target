import subprocess
import sys


def main() -> None:
    """暂存当前工作区后，依次运行 autoflake、isort 和 black 格式化项目。"""
    subprocess.run(["git", "add", "--all"], check=True)
    subprocess.run([sys.executable, "-m", "autoflake", "scripts", "router"], check=True)
    subprocess.run([sys.executable, "-m", "isort", "scripts", "router"], check=True)
    subprocess.run([sys.executable, "-m", "black", "scripts", "router"], check=True)
