"""Hand formulas and a can of known size."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
import trimesh

from ssim.cli import main
from ssim.thermal.model import ShotHeat, materials, rings
from ssim.thermal.run import can_thread
from ssim.thermal.strength import EDGE, Loads, cone_stress, find_parts, peak_response, plate_stress, rounds_to_crack, strength, tube_stress
from tests.acoustics.test_post import make_run

T = np.linspace(0, 5e-3, 2000)


def disc(inner, outer, z0, z1):
    m = trimesh.creation.annulus(r_min=inner, r_max=outer, height=z1 - z0, sections=180)
    m.apply_translation([0, 0, (z0 + z1) / 2])
    return m


def can():
    """Tube 20/24 mm, 4 mm caps and a 3 mm baffle in the middle, in m."""
    return trimesh.util.concatenate([disc(20, 24, 0, 100), disc(6.35, 20, 0, 4), disc(5, 20, 48, 51), disc(5, 20, 96, 100)]).triangles / 1e3


CHAMBERS = [
    {"id": "BC", "z_from_mm": 4, "z_to_mm": 49.5, "gas_from_mm": 4, "gas_to_mm": 48, "bore_mm": 10},
    {"id": "B1", "z_from_mm": 49.5, "z_to_mm": 96, "gas_from_mm": 51, "gas_to_mm": 96, "bore_mm": 10},
]


def loads(bc=2e6, b1=1e6):
    ramp = np.clip(T / 3e-3, 0, 1)
    return Loads(can(), CHAMBERS, T, np.array([bc * ramp, b1 * ramp]), 3000.0, (0.0127, 0.0, 0.012))


def test_stress_matches_the_books():
    assert tube_stress(1e6, 0.0199, 0.0201) == pytest.approx(1e6 * 0.02 / 0.0002, rel=0.01)
    # Clamped disc: 3/4 p (a/t)^2 at the edge, and a pinhole leaves that alone but doubles the middle's 3/8 (1 + nu).
    tiny = plate_stress(1e6, 0.02, 2e-6, 0.002, nu=0.3)
    assert tiny == pytest.approx(max(0.75, 0.75 * 1.3) * 1e6 * 100, rel=0.01)


def test_a_cone_is_stronger_than_a_flat_plate():
    # A 45 degree cone carries p r / (t cos 45) around it.
    assert cone_stress(1e6, 0.02, 0.002, np.sqrt(0.5)) == pytest.approx(EDGE * 1e6 * 10 * np.sqrt(2), rel=1e-6)
    assert cone_stress(1e6, 0.02, 0.002, 1.0) > plate_stress(1e6, 0.02, 0.005, 0.002) > cone_stress(1e6, 0.02, 0.002, np.sqrt(0.5))
    r, z = np.array([5, 20, 20, 5]), np.array([45, 60, 60 + 3 * np.sqrt(2), 45 + 3 * np.sqrt(2)])
    cone = trimesh.creation.revolve(np.column_stack([r, z])[[0, 1, 2, 3, 0]], sections=180)
    tri = trimesh.util.concatenate([disc(20, 24, 0, 100), cone]).triangles / 1e3
    chambers = [CHAMBERS[0] | {"gas_to_mm": 60}, CHAMBERS[1] | {"gas_from_mm": 49}]
    baffle = next(p for p in find_parts(Loads(tri, chambers, T, loads().p), rings(tri)) if p.kind == "baffle")
    assert baffle.thickness * 1e3 == pytest.approx(3, rel=0.02)
    assert baffle.stress(materials()["pla"]) == pytest.approx(cone_stress(1e6, 0.02, 0.003, np.sqrt(0.5)), rel=0.05)


def test_a_sudden_load_counts_twice_and_a_slow_one_once():
    assert peak_response(T, np.ones_like(T), 5000) == pytest.approx(2, rel=0.01)
    assert peak_response(T, np.clip(T / 4e-3, 0, 1), 5000) == pytest.approx(1, rel=0.03)


def test_parts_are_measured_from_the_mesh():
    body = rings(can())
    found = {p.name: p for p in find_parts(loads(), body)}
    assert set(found) == {"BC tube", "B1 tube", "BC–B1 baffle", "Rear cap", "Front cap", "Thread"}
    size = {k: v.thickness * 1e3 for k, v in found.items()}
    assert size["BC tube"] == pytest.approx(4, rel=0.01) and size["BC–B1 baffle"] == pytest.approx(3, rel=0.01)
    assert size["Rear cap"] == pytest.approx(4, rel=0.01) and size["Front cap"] == pytest.approx(4, rel=0.01)
    pla = materials()["pla"]
    assert found["BC tube"].stress(pla) == pytest.approx(tube_stress(2e6, 0.020, 0.024), rel=0.03)
    assert found["BC–B1 baffle"].stress(pla) == pytest.approx(plate_stress(1e6, 0.020, 0.005, 0.003), rel=0.05)


def test_heat_and_the_worst_case_lower_the_margin():
    body = rings(can())
    inside = body.r < 0.021
    cold = ShotHeat(np.zeros(len(body.z)), np.zeros(len(body.z)), 300.0)
    hot = ShotHeat(400.0 * inside * body.volume / body.volume[inside].sum(), np.zeros(len(body.z)), 300.0)
    chosen = [materials()[m] for m in ("pla", "in718")]
    a, b = (strength(loads(), body, h, chosen, 30, 15, 293.15)["materials"] for h in (cold, hot))
    assert list(a) == ["pla"]
    assert a["pla"]["worst_margin"] == pytest.approx(a["pla"]["margin"] * 0.9 / (1.04 * 1.08), rel=0.02)
    assert b["pla"]["margin"] < a["pla"]["margin"]
    tube = next(p for p in a["pla"]["parts"] if p["name"] == "BC tube")
    assert tube["margin"] == pytest.approx(40.5e6 / tube_stress(2e6, 0.020, 0.024), rel=0.03)
    assert strength(loads(), body, cold, [materials()["in718"]], 30, 15, 293.15) is None


def test_cracking_follows_the_bars():
    assert rounds_to_crack(0.8, "plain") == 1148 and rounds_to_crack(1.2, "plain") == 0
    assert rounds_to_crack(0.2, "plain") == pytest.approx(601_232, rel=0.05)
    assert rounds_to_crack(0.53, "plain") == pytest.approx(7567, rel=0.1)
    assert rounds_to_crack(0.4, "carbon") == pytest.approx(1_000_000, rel=0.05)


def test_the_thread_comes_from_the_mount():
    run = SimpleNamespace(cartridge=("9mm-luger",))
    direct = can_thread(run, {"muzzle_z_mm": 14, "mount": {"barrel_thread": "1/2x28", "barrel_thread_length_mm": 12, "stack": []}})
    assert direct == pytest.approx((0.0127, 0.002, 0.014))
    piece = {"id": "ecco-hub-direct-mr", "barrel_thread": "M15x1", "can_thread": "1-3/8x24", "can_seat_z_mm": 0}
    major, start, end = can_thread(run, {"mount": {"stack": [piece]}})
    assert major == pytest.approx(0.0349, abs=1e-4) and start == 0 and 0.003 <= end <= 0.06
    assert can_thread(run, {"mount": {"stack": [piece | {"id": "my-own"}]}}) is None
    own = piece | {"id": "uploaded-adapter", "can_thread": "1-1/2x8", "can_thread_length_mm": 12}
    assert can_thread(run, {"mount": {"stack": [own]}}) == pytest.approx((0.0381, 0, 0.012))


def test_the_command_adds_it_to_the_heat_file(tmp_path, capsys):
    run = make_run(tmp_path / "can", True, 20.0)
    trimesh.Trimesh(**trimesh.triangles.to_kwargs(can() * 1e3)).export(run / "geometry/can.stl")
    path = run / "geometry/geometry.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"chambers": CHAMBERS, "mount": {"barrel_thread": "1/2x28", "stack": []}}))
    ramp = 101325 + 2e6 * np.clip(T / 3e-3, 0, 1)
    (run / "out/chambers.csv").write_text("t_s,p_BC,p_B1\n" + "".join(f"{t},{p},{p / 2}\n" for t, p in zip(T, ramp)))
    assert main(["post", str(run), "--material", "in718", "--material", "pla"]) == 0
    text = (run / "post/heat.json").read_text()
    found = json.loads(text)["strength"]
    assert "NaN" not in text and found["label"] == "A screening estimate, not a safety rating" and found["rounds"] == 15
    assert found["materials"]["pla"]["verdict"] == "fail" and "strength, PLA" in capsys.readouterr().out
