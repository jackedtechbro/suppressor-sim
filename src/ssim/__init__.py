"""3D bullet-in-can suppressor simulator."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("ssim")
except PackageNotFoundError:  # copied into a container without being installed
    __version__ = "source"

# Goes up by one when the same setup can give different figures: a change in the solver, the barrel model, the barrel's shape
# or how a figure is worked out. Every run keeps it, so a viewer can tell when a file is out of date.
# 1: before December 27, 2026. 2: the load's chamber and right starting gas, exact wall pressure for propellant gas.
# 3: strong shocks along the grid no longer break up into fingers.
SOLVER_VERSION = 3

# Results files were named .ssim up to December 27, 2026. What is inside didn't change, so both names open.
EXTENSION, OLD_EXTENSION = ".gcsim", ".ssim"
