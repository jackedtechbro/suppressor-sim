import numpy as np
import pytest

from ssim.acoustics.crack import crack, wave, whitham_n_wave
from ssim.ballistics.bullet import Bullet

# Sizes are typical of the service bullets, not from the papers.
M855 = Bullet("m855", 0.004, 0.00569, 0.0230, "ogive", 0.0125, 0.0008, "boat_tail", 0.0025, 0.0047)
M80 = Bullet("m80", 0.0095, 0.00782, 0.0289, "ogive", 0.0190, 0.0015, "boat_tail", 0.0045, 0.0063)


@pytest.mark.parametrize("bullet, a, b, mach", [(M855, 144.39, 0.1757, 2.4), (M80, 178.11, 0.1996, 2.2)])
@pytest.mark.parametrize("miss", [3, 10, 25])
def test_duration_matches_measured_rifle_shots(bullet, a, b, mach, miss):
    """Volgyesi et al., MobiSys 2007, section 6.5: best fits T = a * miss^b in microseconds over 196 shots."""
    t, p = wave(bullet.outline(), mach, miss)
    assert t[np.argmin(p)] * 1e6 == pytest.approx(a * miss**b, rel=0.15)


@pytest.mark.parametrize("bullet", [M855, M80])
@pytest.mark.parametrize("mach", [1.3, 2.5])
def test_peak_lies_between_the_usual_formula_and_measurements(bullet, mach):
    """Flamme & Murphy 2019: small rifle bullets measure about 2 dB above the closed formula (Stoughton 1997)."""
    _, p = wave(bullet.outline(), mach, 5.0)
    peak, _ = whitham_n_wave(bullet.diameter_m, bullet.length_m, mach, 5.0)
    assert -0.3 < 20 * np.log10(p.max() / peak) < 2.5


def test_far_field_decay():
    near, far = (wave(M80.outline(), 2.0, miss)[1].max() for miss in (5, 40))
    assert np.log(near / far) / np.log(8) == pytest.approx(0.75, abs=0.03)


def test_subsonic_bullets_make_none_and_the_muzzle_never_hears_it():
    assert crack(M80.outline(), 320.0, 1.0, 343.0, 101325.0) is None
    found = crack(M80.outline(), 700.0, 1.0, 343.0, 101325.0)
    assert 140 < found["peak_dB"] < 160 and found["peak_dBA"] < found["peak_dB"] + 1
    assert found["heard_from_m"] == pytest.approx(1 / np.sqrt((700 / 343) ** 2 - 1))
