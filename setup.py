"""Build the Harness-owned packages from src."""

from setuptools import find_packages, setup

setup(packages=find_packages("src"), package_dir={"": "src"})
