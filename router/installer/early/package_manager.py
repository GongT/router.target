import shutil
from abc import ABC, abstractmethod
import subprocess
import sys
from typing import override
from router.low import *
from .package_name_override import PACKAGE_NAME_OVERRIDE


class Installer(ABC):
    distro: str
    to_install: list[str] = []

    def __init__(self, distro: str):
        self.distro = distro

    @abstractmethod
    def make_command(self, action: str) -> list[str]:
        raise NotImplementedError()

    def convert_packages(self, *packages: str) -> list[str]:
        result: list[str] = []
        for pkg_name in packages:
            mapper = PACKAGE_NAME_OVERRIDE.get(pkg_name)
            if not mapper or self.distro not in mapper:
                continue

            result.append(PACKAGE_NAME_OVERRIDE[pkg_name][self.distro])
        return result

    def queue(self, *packages: str) -> Installer:
        self.to_install.extend(self.convert_packages(*packages))
        return self

    def install(self) -> None:
        packages = self.to_install.copy()
        self.to_install.clear()

        if len(packages) == 0:
            return

        try:
            output.info("Installing packages: {0}", ", ".join(packages))
            commands = self.make_command("install")
            subprocess.run(
                [*commands, *packages],
                check=True,
                capture_output=True,
                encoding="utf-8",
            )
        except subprocess.CalledProcessError as e:
            output.error("Command failed with exit code {0}", e.returncode)
            output.println(e.stdout)
            output.println(e.stderr)
            sys.exit(1)

    def new(self):
        return type(self)(self.distro)


class DNF(Installer):
    @override
    def make_command(self, action: str) -> list[str]:
        if action == "install":
            return ["dnf", "install", "-y"]
        raise NotImplementedError()


class APT(Installer):
    @override
    def make_command(self, action: str) -> list[str]:
        if action == "install":
            return ["apt", "install", "-y"]
        raise NotImplementedError()


class Pacman(Installer):
    @override
    def make_command(self, action: str) -> list[str]:
        if action == "install":
            return ["pacman", "-S", "--noconfirm"]
        raise NotImplementedError()


class PackageManager:
    distro: str
    installer: Installer

    def __init__(self):
        self.distro = ""

        lsb = Path("/etc/os-release")
        if lsb.exists():
            lines = lsb.read_text().splitlines()
            for line in lines:
                if line.startswith("ID="):
                    self.distro = line.strip().split("=")[1].strip('"').lower()
                    break

            if self.distro in ["ubuntu", "debian"]:
                self.installer = APT(self.distro)
            elif self.distro in ["centos", "rhel", "fedora"]:
                self.installer = DNF(self.distro)
            elif self.distro == "arch":
                self.installer = Pacman(self.distro)
            else:
                raise RuntimeError(
                    _("Unsupported distribution: {0}").format(self.distro)
                )
        else:
            raise RuntimeError(_("Unsupported distribution: {0}").format(_("Unknown")))

    def commit(self) -> None:
        self.installer.install()

    def ensure_command(self, binary: str, package: str):
        if shutil.which(binary) is None:
            self.installer.queue(package)

    def install_command(self, binary: str, package: str, commit: bool = False) -> Path:
        path = shutil.which(binary)
        if path is None:
            if commit:
                self.installer.queue(package).install()
            else:
                self.installer.new().queue(package).install()
            path = shutil.which(binary)
            if path is None:
                raise RuntimeError(
                    _("Executable '{0}' still not found after installation").format(
                        binary
                    )
                )
        return Path(path)


__all__ = ["PackageManager"]
