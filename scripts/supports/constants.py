import re
from pathlib import Path

SUPPORTS_DIR = Path(__file__).resolve().parent
SCRIPT_DIR = SUPPORTS_DIR.parent
PROJECT_ROOT = SCRIPT_DIR.parent
CONFIG_PATH = SCRIPT_DIR.joinpath("config.yaml")
PACKAGE_LIST = SCRIPT_DIR.joinpath("guest-packages.lst")
SYSROOT = SCRIPT_DIR.joinpath("sysroot")
DEVELOPMENT = PROJECT_ROOT.joinpath(".development")
DNF_ROOT = DEVELOPMENT.joinpath("dnf-root")
BASE_ROOT = DEVELOPMENT.joinpath("base-root")
VM_ROOTS = DEVELOPMENT.joinpath("roots")
BOOT_DIR = DEVELOPMENT.joinpath("boot")
RUN_DIR = Path("/run/router-lab")
LOGIN_USER = "routerlab"
PRIVATE_MOUNT_NAMESPACE_ENV = "ROUTER_LAB_PRIVATE_MOUNT_NS"
MANAGED_NAMESPACE = "urn:router-lab:v1"
VM_NAME_PATTERN = re.compile(r"(?:dev-router|isp|client-[1-9][0-9]*)\Z")
# 项目根目录，其中会有.git
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
