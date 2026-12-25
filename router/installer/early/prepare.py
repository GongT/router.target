import os
import subprocess
import sys
from .package_manager import PackageManager
from router.low import *


def prepare_installer_environment() -> str:
    install = PackageManager()
    install.ensure_command("python3", "python3")
    poetry = install.install_command("poetry", "poetry", commit=True)
    
    
    subprocess.run([poetry, "install"], check=True)
    
    


def environment_check():
    if sys.platform != "linux":
        raise EnvironmentError(_("Unsupported platform: {0}").format(sys.platform))

    if os.getuid() != 0:
        raise EnvironmentError(_("This script must be run as root"))
