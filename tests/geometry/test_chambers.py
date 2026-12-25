import json
import math

import pytest

from conftest import EXAMPLES
from ssim.geometry import mesh as meshes
from ssim.geometry.prep import inspect, prepare
from ssim.geometry.solids import tube


def area(r_out, r_in=0.0):
    return math.pi * (r_out**2 - r_in**2)


def can(*holes):
    """100 mm long, 15 mm inside radius, washers at z = 40 to 42 and 70 to 72, a 3 mm cap and a 12 mm deep thread hole."""
    solid = tube(0, 100, 18) - tube(-1, 12, 5.8) - tube(-1, 101, 5)
    for z0, z1 in ((12, 40), (42, 70), (72, 97)):
        solid -= tube(z0, z1, 15)
    for hole in holes:
        solid -= hole
    return solid


def write(solid, path):
    meshes.write_stl(meshes.from_solid(solid), path)
    return path


def test_known_volumes(tmp_path):
    g = prepare(write(can(), tmp_path / "can.stl"), "9mm-luger", 406.4, barrel_thread="1/2x28", thread_length_mm=12, seat_z=0).geometry
    assert [c["id"] for c in g["chambers"]] == ["BC", "B1", "B2"] and g["chamber_passages"] == []
    # A chamber ends in the middle of its bore, so it owns half of each washer's hole.
    want = [area(15) * 28 + area(5), area(15) * 28 + 2 * area(5), area(15) * 25 + 2.5 * area(5)]
    for c, volume, ends in zip(g["chambers"], want, ((12, 41), (41, 71), (71, 98.5))):
        assert c["volume_mm3"] == pytest.approx(volume, rel=0.02)
        assert (c["z_from_mm"], c["z_to_mm"]) == pytest.approx(ends, abs=0.15)
        assert c["bore_mm"] == pytest.approx(10, abs=0.01) and c["open_to"] == []
        x, y, z = c["probe_mm"]
        assert 5 < math.hypot(x, y) < 15 and ends[0] < z < ends[1]


def test_side_openings(tmp_path):
    """Wide holes through a washer join two chambers. A thin gap that links them is a passage with its own volume."""
    wide = can(tube(39, 43, 3).translate([10, 0, 0]))
    g = prepare(write(wide, tmp_path / "wide.stl"), "9mm-luger", 406.4, barrel_thread="1/2x28", thread_length_mm=12, seat_z=0).geometry
    assert [c["open_to"] for c in g["chambers"]] == [["B1"], ["BC"], []]
    assert g["chambers"][0]["openings"] == [{"to": "B1", "area_mm2": pytest.approx(area(3), rel=0.1)}]
    thin = can(tube(39, 43, 14.5, 12.5))
    # The gap cuts the middle of the washer loose, so spokes hold it.
    thin += tube(39.9, 42.1, 15.5, 5) ^ (tube(30, 50, 1.5).rotate([90, 0, 0]).translate([0, 50, 41]))
    g = prepare(write(thin, tmp_path / "thin.stl"), "9mm-luger", 406.4, barrel_thread="1/2x28", thread_length_mm=12, seat_z=0).geometry
    assert [c["open_to"] for c in g["chambers"]] == [[], [], []]
    assert g["chamber_passages"] and sum(p["volume_mm3"] for p in g["chamber_passages"]) < area(14.5, 12.5) * 2.5
    assert all(p["connects"] == ["BC", "B1"] for p in g["chamber_passages"])
    # Two 3 mm spokes block part of the 2 mm gap.
    for to in ("BC", "B1"):
        total = sum(o["area_mm2"] for p in g["chamber_passages"] for o in p["openings"] if o["to"] == to)
        assert total == pytest.approx(area(14.5, 12.5) - 2 * 3 * 2, rel=0.1)


def test_vent_opens_to_the_outside(tmp_path):
    g = prepare(write(can(tube(90, 101, 3).translate([10, 0, 0])), tmp_path / "can.stl"), "9mm-luger", 406.4,
                barrel_thread="1/2x28", thread_length_mm=12, seat_z=0).geometry
    assert [c["open_to"] for c in g["chambers"]] == [[], [], ["outside"]]
    assert g["chambers"][2]["openings"] == [{"to": "outside", "area_mm2": pytest.approx(area(3), rel=0.1)}]


def test_examples():
    path = EXAMPLES / "traditional"
    total = json.loads((path / "geometry.json").read_text())["volumes_mm3"]["total_mm3"]
    g = prepare(path / "can.stl", "9mm-luger", 406.4, barrel_thread="1/2x28", thread_length_mm=12.7).geometry
    assert [c["id"] for c in g["chambers"]] == ["BC", "B1", "B2", "B3", "B4", "B5", "B6"]
    assert sum(c["volume_mm3"] for c in g["chambers"]) == pytest.approx(total, rel=0.01)
    flow = prepare(EXAMPLES / "advanced-final" / "can.stl", "9mm-luger", 406.4, barrel_thread="1/2x28", thread_length_mm=12.7).geometry
    assert len(flow["chambers"]) == 7
    # Its outer channel runs the length of the can and reaches back behind the muzzle.
    channel = flow["chamber_passages"][0]
    assert channel["connects"] == ["BC", "B1", "B2", "B3", "B4", "B5", "B6", "outside"] and channel["gas_from_mm"] < flow["muzzle_z_mm"]


def test_before_a_mount_is_chosen(hub_can):
    report = inspect(hub_can)
    assert [c["id"] for c in report["chambers"]] == ["BC", "B1", "B2", "B3", "B4", "B5", "B6"]


def test_bare_has_none():
    assert prepare(None, "9mm-luger", 406.4, barrel_thread="1/2x28").geometry["chambers"] == []
