from dataclasses import replace

import numpy as np
import pytest
import trimesh

from ssim.thermal.model import Heating, ShotHeat, materials, metal, on_rings, outside_loss, ring_volumes, rings, string


def tube(inner=0.02, outer=0.025, length=0.1):
    mesh = trimesh.creation.annulus(r_min=inner, r_max=outer, height=length, sections=180)
    mesh.apply_translation([0, 0, length / 2])
    return mesh


BODY = rings(tube().triangles)


def flat(material, **changes):
    """The same material with properties that don't change with temperature."""
    return replace(materials()[material], conductivity=[[293, 1e4]], specific_heat=[[293, 500]], **changes)


def even(body, joules, per_K=0.0, wall=300.0):
    share = body.volume / body.volume.sum()
    return ShotHeat(joules * share, per_K * share, wall)


def test_metal_volume_matches_the_mesh():
    mesh = tube()
    assert ring_volumes(metal(mesh.triangles)).sum() == pytest.approx(mesh.volume, rel=0.01)
    baffled = trimesh.util.concatenate([mesh, trimesh.creation.annulus(r_min=0.005, r_max=0.015, height=0.003)])
    assert ring_volumes(metal(baffled.triangles)).sum() == pytest.approx(baffled.volume, rel=0.01)
    assert BODY.skin.sum() == pytest.approx(2 * np.pi * 0.025 * 0.1, rel=0.01)


def test_cooling_matches_the_exact_lumped_answer(monkeypatch):
    """A metal that conducts perfectly cools as exp(-h A t / m c)."""
    monkeypatch.setattr("ssim.thermal.model.outside_loss", lambda T, *_: np.full(len(T), 25.0))
    m = flat("ss316")
    model = Heating(BODY, m, ambient=293.15, start=600.0)
    tau = BODY.volume.sum() * m.density * 500 / (25 * BODY.skin.sum())
    model.rest(tau, 400)
    assert model.T.max() - model.T.min() < 0.5
    assert model.T.mean() - 293.15 == pytest.approx((600 - 293.15) * np.exp(-1), rel=0.005)


def test_a_string_matches_the_exact_lumped_sawtooth(monkeypatch):
    """Equal shots with cooling between them add up to a geometric series."""
    monkeypatch.setattr("ssim.thermal.model.outside_loss", lambda T, *_: np.full(len(T), 25.0))
    m = flat("ss316", limit_K=360.0)
    capacity = BODY.volume.sum() * m.density * 500
    found = string(BODY, even(BODY, 2000.0), m, rounds_per_min=6, rounds=30)
    decay = np.exp(-10 * 25 * BODY.skin.sum() / capacity)
    peak = 2000 / capacity * (1 - decay ** np.arange(1, 200)) / (1 - decay)
    assert found["peak_K"] - 293.15 == pytest.approx(peak[29], rel=0.01)
    assert found["limit_round"] == np.argmax(293.15 + peak >= 360) + 1
    assert found["heat_per_shot_J"] == pytest.approx(2000)
    along, shots = found["along"], found["by_shot"]
    assert np.nanmax([along["inside_K"], along["outside_K"]]) == pytest.approx(found["peak_K"]) and len(shots["inside_K"]) == 31
    assert np.nanmax(shots["outside_K"], axis=1) == pytest.approx(found["shot_outside_K"])


def test_heat_spreads_along_a_bar_as_the_exact_solution(monkeypatch):
    """A cosine temperature along an insulated bar dies away as exp(-a (pi/L)^2 t)."""
    monkeypatch.setattr("ssim.thermal.model.outside_loss", lambda T, *_: np.zeros(len(T)))
    m = replace(materials()["al7075"], conductivity=[[293, 131]], specific_heat=[[373, 962]])
    model = Heating(BODY, m)
    wave = np.cos(np.pi * BODY.z / 0.1)
    model.T = 400 + 50 * wave
    spread = 131 / (2800 * 962)
    seconds = 1 / (spread * (np.pi / 0.1) ** 2)
    model.rest(seconds, 400)
    assert model.T.max() - 400 == pytest.approx(50 * np.exp(-1), rel=0.01)
    assert (model.T @ BODY.volume) / BODY.volume.sum() == pytest.approx(400, abs=0.2)


def test_a_hot_wall_takes_less_heat():
    m = flat("in718")
    model = Heating(BODY, m, start=800.0)
    # Gas at 800 K has nothing left to give a wall at 800 K.
    model.shot(even(BODY, joules=5000.0, per_K=10.0, wall=300.0))
    assert model.T == pytest.approx(800.0)


def test_heat_lands_on_the_nearest_metal():
    heat = on_rings(BODY, np.array([0.05]), np.array([0.019]), np.array([10.0]), np.array([0.1]), 300)
    hit = np.flatnonzero(heat.energy)
    assert len(hit) == 1 and BODY.r[hit[0]] == pytest.approx(0.0205, abs=1e-4)


def test_still_air_and_radiation_are_in_the_usual_range():
    # Churchill & Chu for a 50 mm cylinder at 400 K in 293 K air is about 7.6 W/m2 K.
    assert outside_loss(np.array([400.0]), 0.05, 0.0, 293.15)[0] == pytest.approx(7.6, abs=0.5)
    assert outside_loss(np.array([800.0]), 0.05, 0.9, 293.15)[0] > 40


def test_every_material_is_complete():
    needed = {"ti64", "ti64_lpbf", "ss174", "ss316", "ss316l_lpbf", "in718", "in718_lpbf", "al7075", "pa6cf"}
    assert needed <= set(materials())
    for m in materials().values():
        assert m.limit_K > 320 and 0 < m.emissivity < 1 and m.sources and m.limit_reason
        assert (np.diff(np.array(m.conductivity)[:, 0]) > 0).all()
