"""3D bullet-in-can suppressor simulator."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("ssim")
except PackageNotFoundError:  # copied into a container without being installed
    __version__ = "source"
