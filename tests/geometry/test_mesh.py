import numpy as np
import pytest
import trimesh

from ssim.geometry import mesh as meshes
from ssim.geometry import plain
from ssim.geometry.mesh import GeometryError, Mesh
from ssim.geometry.prep import inspect, open_can
from ssim.geometry.solids import tube

BORES = [z0 for z0, _ in plain.WASHERS]


def write(mesh, path):
    meshes.write_stl(mesh, path)
    return path


def soup(mesh):
    return Mesh(mesh.triangles.reshape(-1, 3), np.arange(3 * len(mesh.faces)).reshape(-1, 3))


@pytest.mark.parametrize("angles, scale", [((0.4, 0.7, 0.3), 1 / 25.4), ((np.pi / 2, 0, 0), 1), ((np.pi, 0, 0), 0.1), ((2.5, -1.1, 0), 1)])
def test_any_position_and_units(plain_can, tmp_path, angles, scale):
    turn = trimesh.transformations.euler_matrix(*angles)[:3, :3]
    path = write(meshes.read_stl(plain_can).moved(turn, (12, -40, 7), scale), tmp_path / "can.stl")
    can = open_can(path)
    assert can.units == {1: "mm", 0.1: "cm"}.get(scale, "in") and can.units_sure and can.mount_end_sure
    assert np.dot(can.source_axis, turn @ [0, 0, 1]) == pytest.approx(1, abs=1e-6)
    assert can.length == pytest.approx(160, abs=0.01)
    spots = meshes.tight_spots(can.profile, 20)
    assert [s["z_mm"] for s in spots] == pytest.approx(BORES, abs=0.15)
    assert [2 * s["radius"] for s in spots] == pytest.approx([10.2] * 5, abs=0.02)


def test_manual_overrides(plain_can, tmp_path):
    can = open_can(plain_can, units="in", axis="z", mount_end="front")
    assert can.length == pytest.approx(160 * 25.4, rel=1e-5) and can.source_axis == [0, 0, -1]
    with pytest.raises(ValueError, match="axis must be"):
        open_can(plain_can, axis="up")


def test_inspect_suggests_the_mount(plain_can, hub_can):
    assert inspect(plain_can)["suggested_mount"] == "direct"
    assert inspect(hub_can)["suggested_mount"] == "hub"


def test_repairs_holes_flips_and_cracks(plain_can):
    whole = meshes.repair(meshes.read_stl(plain_can))
    broken = soup(whole)
    broken.faces = np.delete(broken.faces, [5, 900, 4000], axis=0)
    broken.faces[100:140] = broken.faces[100:140, ::-1]
    broken.vertices = broken.vertices + np.random.default_rng(1).uniform(-1e-6, 1e-6, broken.vertices.shape)
    fixed = meshes.repair(broken)
    assert meshes.edge_faults(fixed.faces) == (0, 0)
    assert fixed.volume == pytest.approx(whole.volume, rel=1e-4)
    assert any("closed a hole" in n for n in fixed.notes)


def test_inside_out_mesh_is_turned(plain_can):
    whole = meshes.repair(meshes.read_stl(plain_can))
    assert meshes.repair(Mesh(whole.vertices, whole.faces[:, ::-1])).volume == pytest.approx(whole.volume)


def test_unusable_files(tmp_path):
    (tmp_path / "text.stl").write_text("not a mesh")
    with pytest.raises(GeometryError):
        meshes.read_stl(tmp_path / "text.stl")
    with pytest.raises(GeometryError, match="only STL"):
        meshes.read_part(tmp_path / "can.obj")
    solid_rod = write(meshes.from_solid(tube(0, 150, 20)), tmp_path / "rod.stl")
    with pytest.raises(GeometryError, match="no straight bore"):
        open_can(solid_rod)


def test_ends_that_look_alike_are_flagged(tmp_path):
    pipe = write(meshes.from_solid(tube(0, 150, 20, 5)), tmp_path / "pipe.stl")
    can = open_can(pipe)
    assert not can.mount_end_sure and any(i.code == "mount_end_unsure" for i in can.issues)
