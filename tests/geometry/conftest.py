import pytest

from ssim.geometry import mesh as meshes
from ssim.geometry import plain
from ssim.geometry.solids import tube


@pytest.fixture(scope="session")
def plain_can(tmp_path_factory):
    return plain.write_stl(tmp_path_factory.mktemp("plain") / "can.stl")


@pytest.fixture(scope="session")
def hub_can(tmp_path_factory):
    """The plain can with its built-in mount bored out to a 1-3/8x24 tap-drill pocket."""
    solid = plain.solid() - tube(-1, 12.7, 16.95)
    path = tmp_path_factory.mktemp("hub") / "hub.stl"
    meshes.write_stl(meshes.from_solid(solid), path)
    return path
