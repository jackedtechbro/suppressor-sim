import math

import numpy as np
import pytest

from ssim.ballistics.bullet import Bullet
from ssim.ballistics.gradient import make_gradient
from ssim.ballistics.model import HeatLoss, Powder, Resistance, Shot, simulate

# PIBS at c78cfa9 on its own 100 mm D-10 example (UOF-412.json) with the physics
# both codes share: cord grain, no chambrage, drag or mixed charge.
PIBS = {
    "lagrange": {"velocity": 1029.74, "breech": 731.61e6, "exit_base": 67.382e6, "temperature": 1399.05},
    "pidduck_kent": {"velocity": 1031.18, "breech": 730.10e6, "exit_base": 67.659e6, "temperature": 1399.86},
}


def d10_shot(gradient: str) -> Shot:
    u1, exponent, half_web = 1.35e-8, 0.83, 1.798e-3 / 2
    powder = Powder(
        id="NDT-3", impetus=961000, flame_temperature=2525, covolume=1.131e-3, gamma=1.255,
        solid_density=1540, rate=2 * u1 * 1e8**exponent / half_web, exponent=exponent, deterrence=0, taper=0.5,
    )
    bullet = Bullet("OF-412", 15.6, 0.1, 0.4, "ogive", 0.2, 0.0)
    return Shot(
        bullet=bullet, powder=powder, charge=5.5, chamber_volume=7.9e-3, base_start=1.0, barrel_length=5.738,
        bore_area=math.pi * 0.05**2, resistance=Resistance(30e6, 0, 1e-5, 0), heat=HeatLoss(factor=0),
        primer_gas=5.5e-4, gradient=gradient, air_resistance=False,
    )


@pytest.mark.parametrize("gradient", PIBS)
def test_matches_pibs_on_its_own_gun(gradient):
    result = simulate(d10_shot(gradient))
    expected = PIBS[gradient]
    assert result.muzzle_velocity == pytest.approx(expected["velocity"], rel=0.01)
    assert result.peak_pressure == pytest.approx(expected["breech"], rel=0.02)
    assert result.base_pressure[-1] == pytest.approx(expected["exit_base"], rel=0.01)
    assert result.temperature[-1] == pytest.approx(expected["temperature"], rel=0.01)


def test_pidduck_kent_tends_to_lagrange_for_a_light_charge():
    light = make_gradient("pidduck_kent", 0.01, 1.25)
    lagrange = make_gradient("lagrange", 0.01, 1.25)
    assert light.breech == pytest.approx(lagrange.breech, rel=0.01)
    assert light.mean == pytest.approx(lagrange.mean, rel=0.01)
    assert light.kinetic == pytest.approx(lagrange.kinetic, rel=0.01)


@pytest.mark.parametrize("model", ["lagrange", "pidduck_kent"])
def test_gradient_factors_match_its_pressure_profile(model):
    ratio = 0.5
    g = make_gradient(model, ratio, 1.25)
    xi = np.linspace(0, 1, 2001)
    p = g.pressure(xi, base=1.0, breech=1 + g.breech * ratio)
    assert p[-1] == pytest.approx(1.0)
    assert np.trapezoid(p, xi) == pytest.approx(1 + g.mean * ratio, rel=1e-5)
    rho = g.density_shape(xi)
    assert np.trapezoid(rho * xi**2, xi) / np.trapezoid(rho, xi) == pytest.approx(g.kinetic, rel=1e-5)


def test_outline_is_closed_and_ordered():
    bullet = Bullet("b", 0.004, 0.0057, 0.023, "ogive", 0.012, 0.001, "boat_tail", 0.003, 0.0045)
    outline = np.array(bullet.outline())
    assert outline[0].tolist() == [0, 0]
    assert outline[-1].tolist() == [pytest.approx(0.023), 0]
    assert (np.diff(outline[:, 0]) >= 0).all()
    assert outline[:, 1].max() == pytest.approx(0.0057 / 2)
