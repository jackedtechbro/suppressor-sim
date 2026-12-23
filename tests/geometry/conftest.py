from pathlib import Path

import pytest

from ssim.geometry import mesh as meshes
from ssim.geometry.solids import tube

EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "geometry"


@pytest.fixture(scope="session")
def hub_can(tmp_path_factory):
    """The traditional can with its built-in mount bored out to a 1-3/8x24 tap-drill pocket."""
    solid = meshes.read_solid(EXAMPLES / "traditional" / "can.stl") - tube(-1, 12.7, 16.95)
    path = tmp_path_factory.mktemp("hub") / "hub.stl"
    meshes.write_stl(meshes.from_solid(solid), path)
    return path
