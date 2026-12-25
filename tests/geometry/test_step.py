import json

import manifold3d as m3
import numpy as np
import pytest
from OCP.BRep import BRep_Builder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.TopAbs import TopAbs_FACE
from OCP.TopoDS import TopoDS_Compound

from ssim.cli import main
from ssim.geometry import mesh as meshes
from ssim.geometry.mesh import GeometryError
from ssim.geometry.prep import inspect, prepare
from ssim.geometry.step import _parts


def cylinder(z0, z1, r):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, z0), gp_Dir(0, 0, 1)), r, z1 - z0).Shape()


def tube(z0, z1, r_out, r_in):
    return BRepAlgoAPI_Cut(cylinder(z0, z1, r_out), cylinder(z0 - 1, z1 + 1, r_in)).Shape()


def write(path, shapes, unit="MM"):
    writer = STEPControl_Writer()
    Interface_Static.SetCVal_s("write.step.unit", unit)
    for shape in shapes:
        writer.Transfer(shape, STEPControl_AsIs)
    writer.Write(str(path))
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    return path


# A 150 mm can as an assembly: a tube, a threaded end, two washers and a cap that touch face to face.
PARTS = [(0, 150, 18, 15), (0, 12, 15, 5.8), (50, 53, 15, 5), (100, 103, 15, 5), (147, 150, 15, 5)]
VOLUME = sum(np.pi * (a**2 - b**2) * (z1 - z0) for z0, z1, a, b in PARTS)


@pytest.fixture(scope="module")
def assembly(tmp_path_factory):
    return write(tmp_path_factory.mktemp("step") / "can.step", [tube(*p) for p in PARTS])


def test_assembly_becomes_one_watertight_can(assembly, tmp_path):
    result = prepare(assembly, "9mm-luger", 406.4, barrel_thread="1/2x28", thread_length_mm=12)
    assert result.ok and any("5 solids" in i.message for i in result.issues)
    check = result.write(tmp_path / "out")["can"]
    assert check["open_edges"] == 0 and check["nonmanifold_edges"] == 0
    assert check["signed_volume_mm3"] == pytest.approx(VOLUME, rel=0.003)
    assert len(meshes._shells(result.can)) == 1
    assert [s["diameter_mm"] for s in result.geometry["bore_clearance"]] == pytest.approx([10] * 3, abs=0.02)
    assert [c["id"] for c in result.geometry["chambers"]] == ["BC", "B1", "B2"]
    assert result.geometry["source"]["solids"] == 5 and result.geometry["source"]["units"] == "mm"


def test_units_come_from_the_file(tmp_path):
    path = write(tmp_path / "can.stp", [tube(0, 150, 18, 5)], "INCH")
    report = inspect(path)
    assert (report["units"], report["units_sure"], report["length_mm"], report["solids"]) == ("in", True, 150, 1)
    # A file whose stated unit is wrong gives an unlikely size, and --units puts it right.
    small = write(tmp_path / "small.step", [tube(0, 150 / 25.4, 18 / 25.4, 5 / 25.4)])
    assert not inspect(small)["units_sure"]
    fixed = inspect(small, "in")
    assert fixed["length_mm"] == pytest.approx(150, abs=0.01) and fixed["units"] == "in"


def test_loose_surfaces_are_sewn(tmp_path):
    loose, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(loose)
    for face in _parts(tube(0, 150, 18, 5), TopAbs_FACE):
        builder.Add(loose, face)
    mesh = meshes.repair(meshes.read_part(write(tmp_path / "faces.step", [loose])))
    assert mesh.volume == pytest.approx(np.pi * (18**2 - 25) * 150, rel=0.003)
    assert any("sewn" in n for n in mesh.notes)


def test_separate_pieces_are_reported(tmp_path):
    path = write(tmp_path / "two.step", [tube(0, 150, 18, 5), tube(60, 70, 30, 25)])
    assert any("don't touch" in n for n in inspect(path)["notes"])


def test_pieces_with_cavities_are_counted():
    def hollow(x):
        ball = meshes.from_solid(m3.Manifold.sphere(10, 32).translate([x, 0, 0]))
        void = meshes.from_solid(m3.Manifold.sphere(5, 32).translate([x, 0, 0]))
        return [ball.triangles, void.triangles[:, ::-1]]
    triangles = np.concatenate(hollow(0) + hollow(50))
    mesh = meshes.repair(meshes.Mesh(triangles.reshape(-1, 3), np.arange(3 * len(triangles)).reshape(-1, 3)))
    assert meshes.outer_pieces(mesh) == 2


def test_versions_of_one_part_are_reported(tmp_path):
    path = write(tmp_path / "versions.step", [tube(0, 150, 18, 5), tube(0, 150, 18.5, 5)])
    assert any("versions" in n for n in inspect(path)["notes"])


def test_mount_from_step(tmp_path):
    path = write(tmp_path / "mount.step", [tube(-5, 10, 10, 5)], "INCH")
    assert meshes.read_solid(path).volume() == pytest.approx(np.pi * 75 * 15, rel=0.004)


def test_not_a_step_file(tmp_path):
    (tmp_path / "bad.step").write_text("nothing here")
    with pytest.raises(GeometryError, match="not a STEP"):
        meshes.read_part(tmp_path / "bad.step")


def test_json_stays_clean(assembly, capfd):
    assert main(["geometry", "inspect", str(assembly), "--json"]) == 0
    assert json.loads(capfd.readouterr().out)["solids"] == 5
