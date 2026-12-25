"""Against measured jets: Tam, Golebiowski & Seiner 1996 (AIAA 96-1716), figure 4, at 100 jet diameters."""

import numpy as np
import pytest

from ssim.acoustics.jet import bands, expanded, jet_noise, overall
from ssim.acoustics.levels import BANDS_HZ

AIR = (1.4, 287.05)
T0, P0 = 295.0, 101325.0
C0, RHO0 = np.sqrt(1.4 * 287.05 * T0), P0 / (287.05 * T0)


def fine_scale(x):
    """The paper's equation 6, in dB below the peak."""
    q = np.log10(x)
    s = np.log10(20 * x / 3)
    return np.select(
        [x >= 30, x >= 10, x >= 1, x >= 0.15, x >= 0.05],
        [29.77786 - 38.16739 * q, -11.8 - (27.2523 + 0.8091863 * (q - 1) + 14.851964 * (q - 1) ** 2) * (q - 1), -(8.1476823 + 3.6523177 * q) * q**2,
         (-1.0550362 + 4.9774046 * q) * q**2, -3.5 + (11.874876 + 2.1202444 * s + 7.5211814 * s**2) * s],
        9.9 + 14.91126 * q)


@pytest.mark.parametrize("mach, total, from_inlet, highest, peak_hz, low", [(1.49, 2.35, 92.9, 96, 3500, 0), (1.96, 0.99, 83.3, 95, 3000, 0),
                         # Far hotter and faster than a can's jet (3.3 times the speed of sound). There the correlation reads about 6 dB low.
                         (2.0, 4.89, 83.8, 107, 3500, 6)])
def test_overall_level_of_measured_supersonic_jets(mach, total, from_inlet, highest, peak_hz, low):
    T = total * T0 / (1 + 0.2 * mach**2)
    speed = mach * np.sqrt(1.4 * 287.05 * T)
    f = np.geomspace(20, 1e5, 4000)
    # Measured in 122 Hz bands; the peak frequency is read off the figure.
    measured = highest + 10 * np.log10(np.trapezoid(10 ** (fine_scale(f / peak_hz) / 10), f) / 122)
    ours = overall(speed, P0 / (287.05 * T), np.pi / 4, total * T0, 100, np.cos(np.radians(from_inlet)), RHO0, C0)
    assert ours == pytest.approx(measured - low, abs=3 if not low else 1)


def test_bands_add_up_to_the_overall_level():
    # A big slow-peaked jet, so every band that matters lies inside the 500 Hz to 16 kHz list.
    each = bands(100.0, 600.0, np.pi / 4 * 0.12**2, 600.0, 0.0, T0, C0)
    assert each.shape == (len(BANDS_HZ),)
    assert 10 * np.log10(np.sum(10 ** (each / 10))) == pytest.approx(100, abs=1.0)


def test_the_expanded_jet_comes_back_from_its_fluxes():
    t = np.linspace(0, 5e-3, 101)
    speed, T, area = 500.0, 400.0, 8e-5
    rho = P0 / (287.05 * T)
    m = rho * speed * area
    one = np.ones_like(t)
    flow = {"t_s": t, "mdot_kg_s": m * one, "momentum_N": m * speed * one, "enthalpy_W": m * (1004.675 * T + speed**2 / 2) * one, "gas_mdot_kg_s": 0 * one}
    jet = expanded(flow, AIR, (1.24, 346), P0)
    assert jet["speed"][0] == pytest.approx(speed) and jet["area"][0] == pytest.approx(area, rel=1e-6)
    found = jet_noise(flow, (0, 0, 0), (1, 0, 0), AIR, (1.24, 346), P0, T0)
    steady = overall(speed, rho, area, 0, 1.0, 0.0, RHO0, C0)
    assert found["level_dB"] == pytest.approx(steady, abs=0.05)
    assert jet_noise({**flow, "momentum_N": m * 50 * one}, (0, 0, 0), (1, 0, 0), AIR, (1.24, 346), P0, T0) is None
