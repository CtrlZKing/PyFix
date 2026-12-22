"""Adds ``pyfix_idle.pth`` to the wheel; all other metadata is in pyproject.toml."""

import os

from setuptools import setup
from setuptools.command.build_py import build_py

PTH = "pyfix_idle.pth"


class BuildWithPth(build_py):
    """A ``.pth`` must sit at the top of site-packages, next to the packages."""

    def run(self):
        super().run()
        self.mkpath(self.build_lib)
        self.copy_file(os.path.join("src", PTH), os.path.join(self.build_lib, PTH))

    def get_outputs(self, include_bytecode=1):
        return super().get_outputs(include_bytecode) + [os.path.join(self.build_lib, PTH)]


setup(cmdclass={"build_py": BuildWithPth})
