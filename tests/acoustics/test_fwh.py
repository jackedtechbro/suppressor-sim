import numpy as np
import pytest

from ssim.acoustics.fwh import Surface, cylinder, radiate, read_surface, without_barrel, without_bullet, write_surface
from ssim.acoustics.levels import BANDS_HZ, P_REF, a_response, dB, describe, third_octaves

RHO, C = 1.177, 347.2


def monopole(source, strength, rate, listener_t, x):
    """Exact field of a point source with p r = strength(t - r/c); `rate` is the running integral of `strength`."""
    away = x - source
    r = np.linalg.norm(away, axis=1)
    when = listener_t[:, None] - r / C
    p = strength(when) / r
    speed = (strength(when) / C + rate(when) / r) / (r * RHO)
    return p, speed[:, :, None] * (away / r[:, None])[None]


def blast(width=60e-6, start=0.4e-3, size=50.0):
    f = lambda t: size * (1 - 2 * ((t - start) / width) ** 2) * np.exp(-(((t - start) / width) ** 2))  # noqa: E731
    g = lambda t: size * (t - start) * np.exp(-(((t - start) / width) ** 2))  # noqa: E731
    return f, g


def recorded(source, spacing=0.008, dt=5e-6, **kind):
    f, g = blast(**kind)
    x, n, area = cylinder(0.12, -0.05, 0.3, spacing)
    t = np.arange(0, 3e-3, dt)
    p, u = monopole(np.array(source), f, g, t, x)
    return f, Surface(x, n, area, t, p.astype(np.float32), u.astype(np.float32))


@pytest.mark.parametrize("listener", [(1.0, 0.0, 0.19), (0.05, 0.02, -0.7), (0.0, 0.0, 1.5)])
def test_off_centre_monopole_matches_the_exact_field(listener):
    source = (0.02, -0.03, 0.2)
    f, s = recorded(source)
    t, p = radiate(s, listener, RHO, C)
    r = np.linalg.norm(np.array(listener) - source)
    exact = f(t - r / C) / r
    assert np.abs(p - exact).max() < 0.01 * np.abs(exact).max()
    assert describe(t, p)["peak_dB"] == pytest.approx(dB(np.abs(exact).max()), abs=0.05)
    got, want = (np.array(describe(t, q)["bands_dB"]) for q in (p, exact))
    # The pulse has almost nothing in the bands far below its strongest one.
    loud = want > want.max() - 25
    assert loud.sum() >= 8 and np.allclose(got[loud], want[loud], atol=0.3)


def test_a_source_outside_the_surface_adds_nothing():
    f, s = recorded((0.6, 0.0, 0.1))
    t, p = radiate(s, (1.0, 0.0, 0.1), RHO, C)
    assert np.abs(p).max() < 0.02 * 50 / 0.4


def test_the_solver_file_round_trips(tmp_path):
    f, s = recorded((0, 0, 0.2))
    s.p[10, 3], s.u[10, 3] = np.nan, np.nan
    write_surface(tmp_path / "surface.bin", s)
    back = read_surface(tmp_path / "surface.bin")
    assert np.isnan(back.p[10, 3])
    assert np.allclose(np.nan_to_num(back.p), np.nan_to_num(s.p), rtol=6e-4, atol=0.01)
    (tmp_path / "bad").write_bytes(b"nonsense")
    with pytest.raises(ValueError, match="not a recording surface"):
        read_surface(tmp_path / "bad")


def passing_body(speed=300.0, half=0.006, radius=0.0045):
    """Flow around a 9 mm streamlined body (a source and a sink, in linear compressible flow) leaving through the front cap."""
    k = speed * radius**2 * np.hypot(radius, half) / half / 4
    x, n, area = cylinder(0.12, -0.12, 0.12, 0.004)
    t = np.arange(-2e-4, 1e-3, 5e-6)
    beta2, middle, reach = 1 - (speed / C) ** 2, speed * t[:, None], np.hypot(x[:, 0], x[:, 1])
    ahead, behind = x[None, :, 2] - middle - half, x[None, :, 2] - middle + half
    r1, r2 = np.sqrt(ahead**2 + beta2 * reach**2), np.sqrt(behind**2 + beta2 * reach**2)
    out, along = k * beta2 * reach * (1 / r1**3 - 1 / r2**3), k * (ahead / r1**3 - behind / r2**3)
    p, u = RHO * speed * along, np.stack([out * x[:, 0] / reach, out * x[:, 1] / reach, along], axis=2)
    inside = k * (behind / np.hypot(behind, reach) - ahead / np.hypot(ahead, reach)) > speed * reach**2 / 2
    assert inside.any()
    p[inside], u[inside] = np.nan, np.nan
    return Surface(x, n, area, t, p.astype(np.float32), u.astype(np.float32)), middle[:, 0]


def test_a_subsonic_bullet_leaves_through_the_surface_quietly():
    s, middle = passing_body()
    loudest = {}
    for name, surface in (("ours", without_bullet(s, middle + 0.008, middle - 0.008, 0.009)), ("zeros", Surface(s.x, s.n, s.area, s.t, np.nan_to_num(s.p), np.nan_to_num(s.u)))):
        t, p = radiate(surface, (1.0, 0.0, 0.12), RHO, C)
        # The clock starts with the bullet already moving, which makes a switch-on sound first.
        loudest[name] = np.abs(p[t > t[0] + 2.5e-4]).max()
    assert loudest["ours"] < 10 and loudest["zeros"] > 6 * loudest["ours"]


def test_leaving_the_bullet_out_barely_touches_the_blast():
    f, s = recorded((0.0, 0.0, 0.2))
    listener = np.array([1.0, 0.0, 0.2])
    base = 0.2 + 310 * (s.t - 4e-4)
    t, p = radiate(without_bullet(s, base + 0.0166, base, 0.009), listener, RHO, C)
    exact = f(t - 1 / C)
    # Here the blast crosses the cap with the bullet, the worst case.
    assert np.abs(p).max() == pytest.approx(np.abs(exact).max(), rel=0.01)
    assert np.abs(p - exact).max() < 0.05 * np.abs(exact).max()


def test_metal_reads_as_still():
    _, s = recorded((0, 0, 0.2))
    s.p[:, 5], s.u[:, 5] = np.nan, np.nan
    far = np.full(len(s.t), -1.0)
    found = without_bullet(s, far, far, 0.009)
    assert not found.p[:, 5].any() and np.isfinite(found.p).all() and np.isfinite(found.u).all()


def test_the_barrel_is_cut_out_of_the_back_cap_only():
    _, s = recorded((0, 0, 0.2))
    cut = without_barrel(s, 0.01)
    gone = np.hypot(s.x[:, 0], s.x[:, 1]) < 0.01
    assert len(s.x) - len(cut.x) == gone.sum() / 2


def test_a_weighting_matches_the_standard():
    # IEC 61672-1 table 3 design goals.
    table = {500: -3.2, 1000: 0.0, 2000: 1.2, 4000: 1.0, 8000: -1.1, 16000: -6.6}
    centres = [1000 * 10 ** (round(10 * np.log10(f / 1000)) / 10) for f in table]
    assert np.allclose(20 * np.log10(np.abs(a_response(np.array(centres)))), list(table.values()), atol=0.06)


def test_a_tone_lands_in_its_band():
    dt, seconds = 5e-6, 0.1
    t = np.arange(0, seconds, dt)
    p = np.sqrt(2) * P_REF * 1e4 * np.sin(2 * np.pi * 2000 * t)
    bands = dict(zip(BANDS_HZ, third_octaves(p, dt)))
    # 80 dB for 0.1 s, less the faded tail.
    assert bands[2000] == pytest.approx(80 - 10, abs=0.3)
    assert bands[4000] < bands[2000] - 40
