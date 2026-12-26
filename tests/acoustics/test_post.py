"""`ssim post` on mock run folders: a point source at the muzzle, a steady jet and even wall heat."""

import json
from pathlib import Path

import numpy as np
import pytest
import trimesh

from ssim.acoustics.fwh import Surface, cylinder, write_surface
from ssim.acoustics.levels import dB
from ssim.cli import main

AIR = {"gamma": 1.4, "R_J_per_kgK": 287.05, "p_Pa": 101325.0, "T_K": 293.15}
C, RHO = np.sqrt(1.4 * 287.05 * 293.15), 101325 / (287.05 * 293.15)
MUZZLE, FRONT, EXIT_S = 0.014, 0.12, 2e-4


def blast(size, front, end=6e-3):
    """The recording surface around a pulse that leaves the exit at 0.4 ms."""
    x, n, area = cylinder(0.12, -0.05, front + 0.1, 0.008)
    t = np.arange(0, end, 5e-6)
    away = x - np.array([0, 0, front])
    r = np.linalg.norm(away, axis=1)
    s = (t[:, None] - r / C - 4e-4) / 60e-6
    p = size * (1 - 2 * s**2) * np.exp(-(s**2)) / r
    u = (p / C + size * s * 60e-6 * np.exp(-(s**2)) / r**2) / RHO
    u = u[:, :, None] * (away / r[:, None])
    # The barrel and the hot gas in it cross the back cap.
    p[:, (n[:, 2] < 0) & (np.hypot(x[:, 0], x[:, 1]) < 0.0063)] = 5e6
    return Surface(x, n, area, t, np.clip(p, -3e5, 6e5).astype(np.float32), u.astype(np.float32))


def make_run(path: Path, can: bool, size: float, speed: float = 310.0, cartridge: str = "9mm-luger") -> Path:
    (path / "geometry").mkdir(parents=True)
    (path / "handoff").mkdir()
    (path / "out").mkdir()
    front = FRONT if can else MUZZLE
    trimesh.creation.annulus(r_min=0.0045, r_max=0.00635, height=0.4).export(path / "geometry/barrel.stl")
    (path / "geometry/geometry.json").write_text(json.dumps(
        {"muzzle_z_mm": MUZZLE * 1e3, "front_z_mm": front * 1e3, "barrel_length_mm": 406.4, "barrel_bore_mm": 9, "barrel_od_mm": 12.7}))
    outline = [[0, 0], [0, 0.0045], [0.009, 0.0045], [0.015, 0.002], [0.0166, 0]]
    (path / "handoff/handoff.json").write_text(json.dumps(
        {"source": {"cartridge_id": cartridge}, "bullet": {"outline_m": outline}, "motion": {"v_m_per_s": [speed * 0.9, speed]},
         "gas": {"gamma": 1.24, "R_J_per_kgK": 340.0}, "air": AIR}))
    (path / "case.inputs").write_text("run.stop_time = 6e-3\nbullet.handoff = handoff/handoff.json\n")
    t = np.linspace(0, 6e-3, 200)
    base = MUZZLE + speed * (t - EXIT_S)
    (path / "out/probes.csv").write_text("t_s,p_x\n" + "".join(f"{v},101325\n" for v in t))
    (path / "out/diag.csv").write_text("t_s,bullet_base_m\n" + "".join(f"{a},{b}\n" for a, b in zip(t, base)))
    write_surface(path / "out/surface.bin", blast(size, front))
    m, v = 0.02, 450.0
    (path / "out/exit.csv").write_text("t_s,mdot_kg_s,momentum_N,enthalpy_W,area_m2,gas_mdot_kg_s\n" + "".join(
        f"{a},{m},{m * v},{m * (1005 * 420 + v * v / 2)},8e-5,0\n" for a in t))
    if can:
        body = trimesh.creation.annulus(r_min=20, r_max=25, height=FRONT * 1e3)
        body.apply_translation([0, 0, FRONT * 500])
        body.export(path / "geometry/can.stl")
        rows = [f"can,{z / 1e3:.4f},0.0195,1e-4,2.5,0.004\n" for z in np.arange(0.5, 120)]
        (path / "out/wall_heat.csv").write_text("# wall_K=300\npart,z_m,r_m,area_m2,energy_J,h_J_per_K\nbarrel,0,0.005,1,99,1\n" + "".join(rows))
        (path / "out/chambers.json").write_text(json.dumps({"chambers": [{"name": "BC", "z0_m": 0.014, "z1_m": 0.05}, {"name": "B1", "z0_m": 0.05, "z1_m": 0.12}]}))
    return path


def test_command_writes_what_the_pack_reads(tmp_path, capsys):
    can, bare = make_run(tmp_path / "can", True, 20.0), make_run(tmp_path / "bare", False, 200.0)
    assert main(["post", str(can), str(bare), "--material", "in718", "--material", "ti64"]) == 0
    quiet, loud = (json.loads((p / "post/sound.json").read_text()) for p in (can, bare))
    # The source is 1 m from the first microphone in both runs.
    assert loud["spl_1m_dB"] == pytest.approx(dB(200.0), abs=0.15)
    assert loud["spl_1m_dB"] - quiet["spl_1m_dB"] == pytest.approx(20, abs=0.15)
    # The ear is behind the breech, so the can moves the source further away.
    ear = np.hypot(0.152, 0.3 + 0.4064)
    assert loud["spl_ear_dB"] == pytest.approx(dB(200.0 / ear), abs=0.15)
    assert quiet["spl_ear_dB"] == pytest.approx(dB(20.0 / np.hypot(0.152, 0.3 + 0.4064 + FRONT - MUZZLE)), abs=0.2)
    # The pulse starts with a dip, 0.13 ms before its middle.
    assert quiet["reaches_1m_ms"] == pytest.approx((4e-4 + 1 / C - EXIT_S) * 1e3 - 0.13, abs=0.02)
    assert quiet["crack_1m_dBA"] is None and quiet["jet_1m_dBA"] > quiet["jet_ear_dBA"] > 70
    assert len(quiet["spectrum"]["dB"]) == len(quiet["spectrum"]["hz"]) == 16
    trace = quiet["traces"]["m1"]
    assert max(trace["Pa"]) == pytest.approx(20, rel=0.02) and trace["dt_ms"] == pytest.approx(0.005)

    heat = json.loads((can / "post/heat.json").read_text())
    assert not (bare / "post/heat.json").exists()
    assert heat["total_J"] == pytest.approx(300) and [p["name"] for p in heat["parts"]] == ["Rear", "BC", "B1"]
    assert sum(p["J"] for p in heat["parts"]) == pytest.approx(300)
    s = heat["string"]
    assert s["material"] == "Inconel 718, aged" and s["shots"] == list(range(16)) and len(s["K"]) == 16
    assert s["K"][0] < s["K"][-1] == s["peak_K"].__round__(1)
    assert set(heat["strings"]) == {"in718", "ti64"}
    far = s["longer"]
    assert len(far["K"]) == max(heat["counts"]) + 1 and far["K"][:16] == s["K"] and far["outside_K"][:16] == s["outside_K"]
    assert far["by_shot"]["shots"][-1] == max(heat["counts"]) and far["by_shot"]["inside_K"][15] == s["by_shot"]["inside_K"][15]
    assert "none" not in capsys.readouterr().out


def test_a_supersonic_bullet_cracks_and_a_short_run_has_no_level(tmp_path):
    run = make_run(tmp_path / "fast", True, 20.0, speed=720.0, cartridge="300-blk")
    write_surface(run / "out/surface.bin", blast(20.0, FRONT, end=1e-3))
    assert main(["post", str(run), "--material", "ss316"]) == 0
    found = json.loads((run / "post/sound.json").read_text())
    assert 140 < found["crack_1m_dBA"] < 165 and found["crack_heard_from_mm"] > 0
    assert found["spl_1m_dB"] is None or found["spl_1m_dB"] == pytest.approx(dB(20), abs=0.2)
    assert json.loads((run / "post/heat.json").read_text())["string"]["rounds"] == 30


def test_an_old_run_without_records_says_so(tmp_path):
    run = make_run(tmp_path / "old", True, 20.0)
    for name in ("surface.bin", "exit.csv", "wall_heat.csv"):
        (run / "out" / name).unlink()
    assert main(["post", str(run)]) == 0
    found = json.loads((run / "post/sound.json").read_text())
    assert found["spl_1m_dB"] is None and "no surface" in found["notes"][0]
    assert not (run / "post/heat.json").exists()
