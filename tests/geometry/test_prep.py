import json
import math

import numpy as np
import pytest

from ssim.cli import main
from ssim.geometry import mesh as meshes
from ssim.geometry import plain
from ssim.geometry.prep import prepare
from ssim.geometry.solids import tube

REQUIRED = ("muzzle_z_mm", "front_z_mm", "barrel_length_mm", "barrel_bore_mm")
HUB = "generic:1/2x28:1-3/8x24"


def codes(result):
    return {i.code for i in result.issues}


@pytest.mark.parametrize("name", [None, *plain.NAMES])
def test_muzzle_and_front(name, tmp_path):
    """The plain cans hold their mounts already, so the barrel screws straight in."""
    result = plain.prepared(tmp_path, name)
    assert result.ok
    got = json.loads((tmp_path / "geometry.json").read_text())
    assert got["muzzle_z_mm"] == pytest.approx(12.7, abs=0.01)
    assert got["front_z_mm"] == pytest.approx(plain.LENGTH if name else 12.7, abs=0.01)
    assert got["barrel_length_mm"] == 406.4
    assert all(c["open_edges"] == 0 and c["signed_volume_mm3"] > 0 for c in got["mesh_check"].values())
    assert all(s["status"] == "ok" for s in got["bore_clearance"])


def test_stated_seat_is_exact(plain_can):
    result = prepare(plain_can, "9mm-luger", 406.4, barrel_thread="1/2x28", thread_length_mm=12.7, seat_z=0.4)
    assert result.geometry["muzzle_z_mm"] == 13.1


def test_adapter_and_hub_can(hub_can, tmp_path):
    result = prepare(hub_can, "9mm-luger", 406.4, [HUB], "1/2x28", 12.7)
    assert result.ok and codes(result) <= {"worst_case_tight", "worst_case_contact"}
    g = result.geometry
    # The barrel shoulder rests on the back of the 5.08 mm flange, and the flange on the can at z = 0.
    assert g["barrel_shoulder_z_mm"] == pytest.approx(-5.08) and g["muzzle_z_mm"] == pytest.approx(-5.08 + 12.7)
    assert g["rear_z_mm"] == pytest.approx(-5.08, abs=1e-3) and g["front_z_mm"] == pytest.approx(160, abs=0.01)
    checks = result.write(tmp_path)
    assert checks["can"]["open_edges"] == 0
    assert checks["can"]["bbox_mm"][0][2] == pytest.approx(-5.08, abs=1e-3)
    # One body: the flange, the thread and the can are joined, so the rear of the can is sealed around the barrel.
    joined = meshes.repair(meshes.read_stl(tmp_path / "can.stl"))
    assert len(meshes._shells(joined)) == 1
    k = meshes.bore_profile(joined).at(np.arange(-4, 7, 0.5))
    assert k.max() < 12.7 / 2
    assert [s["where"] for s in g["bore_clearance"]][0] == HUB and len(g["bore_clearance"]) == 6


def test_two_mounts_stack(hub_can):
    result = prepare(hub_can, "300-blk", None, ["generic:1/2x28:5/8x24", "ecco-hub-direct"], "1/2x28")
    first, second = result.geometry["mount"]["stack"]
    assert result.ok and first["can_seat_z_mm"] == second["barrel_seat_z_mm"] == pytest.approx(-5.08)
    assert result.geometry["barrel_shoulder_z_mm"] == first["barrel_seat_z_mm"]


def test_muzzle_registering_mount(hub_can):
    """A 13 mm thread in a 7/16 in deep mount rests on its muzzle and holds the shoulder 1.9 mm back."""
    result = prepare(hub_can, "9mm-luger", 406.4, ["ecco-hub-direct-mr"], "M13.5x1LH", 13)
    assert result.ok
    assert result.geometry["muzzle_z_mm"] == pytest.approx(-5.08 + 11.11, abs=0.01)


def test_bullet_clearance(hub_can, tmp_path):
    small = prepare(hub_can, "9mm-luger", 406.4, ["dead-air-keymo-hub"], "1/2x28")
    assert not small.ok and "bullet_contact" in codes(small)
    fine = prepare(hub_can, "223-rem", 406.4, ["dead-air-keymo-hub"], "1/2x28")
    # Its long flash hider reaches the first baffle of the can.
    assert fine.ok and codes(fine) - {"worst_case_tight", "worst_case_contact"} == {"mount_overlap"}
    measured = {"base": "dead-air-keymo-hub", "device": {"bore_mm": 9.6}}
    tight = prepare(hub_can, "9mm-luger", 406.4, [measured], "1/2x28")
    assert tight.ok and "tight_bore" in codes(tight)


def test_wrong_thread_and_long_thread(hub_can):
    direct = prepare(hub_can, "9mm-luger", 406.4, barrel_thread="1/2x28")
    assert not direct.ok and any("1-3/8x24" in i.message for i in direct.issues)
    assert "thread_too_long" in codes(prepare(hub_can, "9mm-luger", 406.4, [HUB], "1/2x28", 25))
    with pytest.raises(ValueError, match="doesn't fit"):
        prepare(hub_can, "9mm-luger", 406.4, [HUB], "5/8x24")


def test_oversize_thread_hole_is_sealed(hub_can, tmp_path):
    wide = meshes.read_solid(hub_can) - tube(-1, 12.7, 17.7)
    meshes.write_stl(meshes.from_solid(wide), tmp_path / "wide.stl")
    result = prepare(tmp_path / "wide.stl", "9mm-luger", 406.4, [HUB], "1/2x28", 12.7)
    assert result.ok and "thread_sealed" in codes(result)
    assert len(meshes._shells(result.can)) == 1


def test_muzzle_override(hub_can):
    result = prepare(hub_can, "9mm-luger", 406.4, [HUB], "1/2x28", 12.7, muzzle_z=10)
    assert result.geometry["muzzle_z_mm"] == 10 and "muzzle_override" in codes(result)


def test_barrel_matches_the_cartridge():
    g = prepare(None, "9mm-luger", 406.4, barrel_thread="1/2x28", thread_length_mm=12.7)
    low, high = g.barrel.vertices[:, 2].min(), g.barrel.vertices[:, 2].max()
    assert (low, high) == (pytest.approx(12.7 - 406.4 - 6), pytest.approx(12.7))
    assert g.geometry["barrel_bore_mm"] == pytest.approx(math.sqrt(4 * 0.0968 / math.pi) * 25.4, abs=1e-3)


@pytest.mark.parametrize("cartridge, load", [("9mm-luger", "147-xtp-ultimate-max"), ("223-rem", "55-fmj-tactical-max")])
def test_barrel_holds_the_gas_the_barrel_model_assumes(cartridge, load):
    """One chamber is narrower than its bore, the other wider."""
    from ssim.ballistics.data import load_cartridge

    c = load_cartridge(cartridge)
    volume, seat = c.chamber(c.load(load))
    barrel = meshes.to_solid(prepare(None, cartridge, 406.4, barrel_thread="1/2x28", thread_length_mm=12.7, load_id=load).barrel)
    inside = tube(12.7 - 406.4, 12.7, 6) - barrel
    assert inside.volume() / 1e9 == pytest.approx(volume + c.bore_area * (0.4064 - seat), rel=2e-3)


def test_command_line(hub_can, tmp_path, capsys):
    out = tmp_path / "job"
    assert main(["geometry", "prep", str(hub_can), "--cartridge", "9mm-luger", "--mount", HUB, "--out", str(out), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    written = json.loads((out / "geometry.json").read_text())
    assert report["ok"] and all(written[k] is not None for k in REQUIRED)
    bad = tmp_path / "bad"
    assert main(["geometry", "prep", str(hub_can), "--cartridge", "9mm-luger", "--barrel-thread", "1/2x28", "--out", str(bad)]) == 1
    assert not bad.exists()
    capsys.readouterr()
    assert main(["mounts", "list", "--json"]) == 0
    assert {"dead-air-keymo-hub", HUB} <= {m["id"] for m in json.loads(capsys.readouterr().out)["mounts"]}
    assert main(["mounts", "show", "ecco-hub-direct", "--barrel-thread", "5/8x24"]) == 0
    assert main(["mounts", "schema"]) == 0


def adapted(tmp_path, solid=None, **dimensions):
    """The can with the wide hole, on the made-up adapter's own STL"""
    meshes.write_stl(meshes.from_solid(plain.wide()), tmp_path / "wide.stl")
    meshes.write_stl(meshes.from_solid(solid or plain.adapter()), tmp_path / "adapter.stl")
    mount = {"id": "own", "name": "Own adapter", "kind": "adapter", "barrel_threads": ["1/2x28"], "can_thread": "1-1/2x8",
             "dimensions": plain.ADAPTER | dimensions, "stl": str(tmp_path / "adapter.stl")}
    return prepare(tmp_path / "wide.stl", "9mm-luger", 406.4, [mount], "1/2x28", 12.7)


def test_an_adapter_from_a_file_seals_at_both_threads(tmp_path):
    made = adapted(tmp_path)
    assert made.ok and "not_merged" not in codes(made), made.issues
    g = made.geometry
    assert (g["mount"]["can_seat_z_mm"], g["barrel_shoulder_z_mm"], g["muzzle_z_mm"], g["rear_z_mm"]) == pytest.approx((0, -16, -3.3, -22), abs=0.05)
    metal = meshes.to_solid(made.can) + meshes.to_solid(made.barrel)
    for z0, z1, r in ((1, 11, 19.05), (-15, -4, 6.35)):
        gap = tube(z0, z1, r + plain.LOOSE, r - plain.LOOSE)
        assert (gap - metal).volume() < 1e-3 * gap.volume()
    # The holes in its side stay open into the first chamber.
    assert (tube(-14, 14, 1.5).rotate([90, 0, 0]).translate([0, 0, 17]) ^ metal).volume() < 1e-3


def test_an_adapter_file_with_the_wrong_hole_is_refused(tmp_path):
    made = adapted(tmp_path, plain.adapter() - tube(-1, 14, 8))
    assert not made.ok and any("Own adapter is 16.0 mm wide" in i.message for i in made.issues)
