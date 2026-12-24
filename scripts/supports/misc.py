from .common import command, fail, info, progress, qemu_identity
from .translation import m


def prepare_environment(config: dict[str, str]):
    """允许 QEMU 用户访问项目共享目录。"""
    progress(m(10041))
    qemu_user = qemu_identity()
    if qemu_user is None:
        fail(m(10172))
    command(
        [
            "setfacl",
            "-R",
            "-m",
            f"u:{qemu_user[0]}:rX",
            config["project_share"],
        ]
    )

    info(m(10042))
