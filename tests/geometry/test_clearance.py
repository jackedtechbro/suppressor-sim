import json
import math

import numpy as np
import pytest

from ssim.ballistics.bullet import Bullet
from ssim.ballistics.data import cartridge_ids, load_cartridge
from ssim.cli import main
from ssim.geometry.clearance import (
    TIGHT_BELOW_MM, Runout, barrel_joint, center_of_mass_m, mount_joints, swept_radius_mm, verdict,
)
from ssim.geometry.library import load_mount, load_threads
from ssim.geometry.prep import inspect, prepare

THREADS = load_threads()
DIRECT = dict(barrel_thread="1/2x28", thread_length_mm=12.7)
# Near enough a plain cylinder, 9 mm wide and 20 mm long.
SLUG = Bullet("slug", 0.01, 0.009, 0.020, "flat", 1e-9, 0.0089999)


def codes(result):
    return {i.code for i in result.issues}


def test_center_of_mass():
    assert center_of_mass_m(SLUG.outline()) == pytest.approx(0.010, rel=1e-4)
    assert center_of_mass_m([[0, 0], [0, 1], [4, 0]]) == pytest.approx(1)  # a cone's is a quarter of the way up


def test_swept_radius_of_a_cylinder():
    yaw = math.radians(2)
    assert swept_radius_mm(SLUG, 2) == pytest.approx(10 * math.sin(yaw) + 4.5 * math.cos(yaw), abs=1e-3)
    assert swept_radius_mm(SLUG, 0) == pytest.approx(4.5)
    with pytest.raises(ValueError, match="yaw"):
        swept_radius_mm(SLUG, 20)


@pytest.mark.parametrize("cartridge", cartridge_ids())
def test_swept_radius_matches_a_turned_bullet(cartridge):
    """Turn every point of the real outline in 3D and measure how far from the axis it gets."""
    yaw, around = math.radians(1.5), np.linspace(0, 2 * math.pi, 73)
    for load in load_cartridge(cartridge).loads.values():
        s, r = np.array(load.bullet.outline()).T * 1000
        s = s - 1000 * center_of_mass_m(load.bullet.outline())
        x = np.outer(r, np.cos(around)) * math.cos(yaw) + s[:, None] * math.sin(yaw)
        swept = np.hypot(x, np.outer(r, np.sin(around))).max()
        assert swept_radius_mm(load.bullet, 1.5) == pytest.approx(swept, abs=1e-6)
        assert swept > load.bullet.diameter_m * 500


def test_barrel_runout_follows_saami():
    joint = barrel_joint(THREADS["1/2x28"], 5, 0.75 * 25.4)
    assert not joint.estimate
    assert joint.runout(5) == pytest.approx(0.0035 * 25.4)
    # Square to .001 in over .75 in, so 7.5 in further on it is .010 in off as well.
    assert joint.runout(5 + 7.5 * 25.4) == pytest.approx(0.0135 * 25.4)
    assert barrel_joint(THREADS["M14x1LH"], 0, 19).estimate


def test_mounts_add_runout():
    barrel = barrel_joint(THREADS["1/2x28"], 0, 19.05)
    kinds = {}
    for ref in ("generic:1/2x28:5/8x24", "ecco-hub-direct", "dead-air-keymo-hub"):
        joints = mount_joints(load_mount(ref, "1/2x28"), 0)
        assert all(j.estimate and j.note for j in joints)
        kinds[ref] = [j.kind for j in joints]
        runout = Runout((barrel, *joints))
        assert barrel.runout(150) < runout.at(150) < barrel.runout(150) + sum(j.runout(150) for j in joints)
        assert runout.at(150, 1) == pytest.approx(barrel.runout(150))
    assert list(kinds.values()) == [["adapter_thread"], ["hub_thread"], ["qd_lock", "hub_thread"]]


def test_verdict_limits():
    assert [verdict(g) for g in (-0.1, 0, 0.01, TIGHT_BELOW_MM - 0.01, TIGHT_BELOW_MM, 1)] == ["fail", "fail", "tight", "tight", "pass", "pass"]


def test_prep_reports_the_worst_case(plain_can, tmp_path):
    result = prepare(plain_can, "9mm-luger", 406.4, **DIRECT)
    result.write(tmp_path)
    g = json.loads((tmp_path / "geometry.json").read_text())
    c, spots = g["clearance"], g["bore_clearance"]
    for spot in spots:
        assert spot["worst_gap_per_side_mm"] == pytest.approx(spot["diameter_mm"] / 2 - c["swept_radius_mm"] - spot["runout_mm"], abs=2e-3)
        assert spot["worst_gap_per_side_mm"] < spot["clearance_per_side_mm"] and spot["status"] == "ok"
    gaps = [s["worst_gap_per_side_mm"] for s in spots]
    assert gaps == sorted(gaps, reverse=True) and c["worst_gap_per_side_mm"] == gaps[-1] and c["worst_at"] == spots[-1]["where"]
    assert c["yaw_deg"] == 1.5 and c["yaw_source"] == c["runout_source"] == "default"
    assert {"bullet yaw", "mount runout"} <= set(g["estimated"])
    assert c["verdict"] == "tight" and "worst_case_tight" in codes(result) and result.ok


def test_overrides(plain_can):
    exact = prepare(plain_can, "9mm-luger", 406.4, load_id="147-xtp-ultimate-max", runout_mm=0, yaw_deg=0, **DIRECT)
    assert all(s["worst_gap_per_side_mm"] == pytest.approx(s["clearance_per_side_mm"], abs=1.1e-3) for s in exact.geometry["bore_clearance"])
    assert exact.geometry["clearance"]["verdict"] == "pass" and not exact.geometry["estimated"]
    crooked = prepare(plain_can, "9mm-luger", 406.4, runout_mm=0.6, **DIRECT)
    c = crooked.geometry["clearance"]
    assert c["runout_at_front_mm"] == 0.6 and c["runout_source"] == "user" and c["verdict"] == "fail"
    # It might touch, so it warns; only a centered bullet that hits stops the export.
    assert crooked.ok and "worst_case_contact" in codes(crooked)
    with pytest.raises(ValueError, match="runout"):
        prepare(plain_can, "9mm-luger", 406.4, runout_mm=-1, **DIRECT)


def test_mount_bore_ignores_joints_ahead_of_it(hub_can):
    g = prepare(hub_can, "223-rem", 406.4, ["dead-air-keymo-hub"], "1/2x28", 12.7).geometry
    device = g["bore_clearance"][0]
    assert device["where"] == "dead-air-keymo-hub"
    assert device["runout_mm"] == pytest.approx(barrel_joint(THREADS["1/2x28"], g["barrel_shoulder_z_mm"], 19.05).runout(device["z_mm"]), abs=1e-3)
    assert [j["kind"] for j in g["clearance"]["joints"]] == ["direct_thread", "qd_lock", "hub_thread"]


def test_bare_muzzle_has_no_clearance():
    assert prepare(None, "9mm-luger", 406.4, **DIRECT).geometry["clearance"] is None


def test_inspect(plain_can, hub_can, capsys):
    plain = inspect(plain_can)
    assert plain["clearance"] is None and plain["bore_clearance"] is None
    full = prepare(plain_can, "9mm-luger", 406.4, **DIRECT).geometry
    assert main(["geometry", "inspect", str(plain_can), "--cartridge", "9mm-luger", "--json"]) == 0
    seen = json.loads(capsys.readouterr().out)
    assert seen["bore_clearance"] == full["bore_clearance"]
    assert seen["clearance"]["worst_gap_per_side_mm"] == full["clearance"]["worst_gap_per_side_mm"]
    assert [j["kind"] for j in inspect(hub_can, cartridge_id="9mm-luger")["clearance"]["joints"]] == ["direct_thread", "hub_thread"]
    assert main(["geometry", "inspect", str(plain_can), "--yaw", "1"]) == 2
