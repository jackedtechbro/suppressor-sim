"""Roar of the gas jet, which the solver's averaged turbulence can't radiate, estimated from published jet-noise data.

Level: the circular-jet correlation of Stone, NASA TM X-71618 (1974), as given in NASA TM-2009-215524, for 90 degrees,

    141 + 10 log[(V/c)^7.5 / (1 + 0.01 (V/c)^4.5)] + 10 log(A/r^2) + 10 w log(rho/rho0) + ambient and convection terms

That report's own newer fit reads about 2.5 dB lower at V/c = 0.5 and 0.8 dB lower at 2.

Spectrum: table I(a) of NASA TM-2009-215524, the same for every direction from straight back to 100 degrees off the back.
Only turbulent mixing is counted. Screech and shock noise would add to it when the jet leaves above ambient pressure.
"""

import numpy as np

from ssim.acoustics.levels import BANDS_HZ, a_response

# 1/3-octave level below the overall one, at log10 of the frequency parameter from -2.2 to 2.0.
SHAPE = np.array([-50.9, -47.9, -44.9, -41.9, -39.1, -36.5, -34.0, -31.6, -29.3, -27.1, -24.9, -22.7, -20.6, -18.5, -16.5, -14.6, -13.1,
                  -12.0, -11.2, -10.7, -10.4, -10.2, -10.4, -10.8, -11.4, -12.3, -13.5, -15.0, -16.6, -18.2, -19.8, -21.4, -23.0, -24.6,
                  -26.2, -27.8, -29.4, -31.0, -32.6, -34.2, -35.8, -37.4, -39.0])
SHAPE_AT = np.linspace(-2.2, 2.0, len(SHAPE))
C_ISA, RHO_ISA = 340.3, 1.225
# Below this the correlation has no data and the jet can't be heard over the blast.
SLOWEST = 0.3
WINDOW_S = 1e-3


def overall(speed, density, area, total_T, listener_r, cos_back, rho0, c0) -> np.ndarray:
    """Overall level in dB of a steady jet fully expanded to `speed`, `density` and `area`. `cos_back` is 1 straight behind it."""
    v = np.asarray(speed) / c0
    w = 3 * v**3.5 / (0.6 + v**3.5) - 1
    convected = 0.62 * v
    return (141 + 20 * np.log10(rho0 / RHO_ISA) + 40 * np.log10(c0 / C_ISA) + 10 * np.log10(area / listener_r**2)
            + 10 * w * np.log10(density / rho0) + 10 * np.log10(v**7.5 / (1 + 0.01 * v**4.5))
            - 15 * np.log10((1 + convected * cos_back) ** 2 + 0.04 * convected**2))


def bands(level, speed, area, total_T, cos_back, T0, c0) -> np.ndarray:
    """Level in each of BANDS_HZ, [..., band]."""
    level, speed, area, total_T = (np.asarray(q, dtype=float)[..., None] for q in (level, speed, area, total_T))
    turned = np.cos(np.arccos(cos_back) * (speed / c0) ** 0.1)
    f = np.array(BANDS_HZ, dtype=float)
    parameter = f * np.sqrt(4 * area / np.pi) / speed * (total_T / T0) ** 0.4 * (1 + turned)
    return level + np.interp(np.log10(parameter), SHAPE_AT, SHAPE)


def expanded(flow: dict, air: tuple[float, float], gas: tuple[float, float], p0: float) -> dict:
    """The jet once it has expanded to outside pressure, from the fluxes through the exit. `air` and `gas` are (gamma, R)."""
    m, share = flow["mdot_kg_s"], np.clip(flow["gas_mdot_kg_s"] / np.maximum(flow["mdot_kg_s"], 1e-12), 0, 1)
    cp = share * gas[0] * gas[1] / (gas[0] - 1) + (1 - share) * air[0] * air[1] / (air[0] - 1)
    R = share * gas[1] + (1 - share) * air[1]
    v = np.maximum(flow["momentum_N"], 0) / np.maximum(m, 1e-12)
    total = flow["enthalpy_W"] / np.maximum(m, 1e-12) / cp
    T = np.maximum(total - v**2 / (2 * cp), 0.2 * total)
    density = p0 / (R * np.maximum(T, 1.0))
    return {"speed": v, "density": density, "total_T": total, "area": m / (density * np.maximum(v, 1e-9))}


def jet_noise(flow: dict, exit_point, listener, air, gas, p0: float, T0: float) -> dict | None:
    """Loudest millisecond and exposure at `listener`, treating the jet as steady at each instant. None without a fast enough jet."""
    c0, rho0 = np.sqrt(air[0] * air[1] * T0), p0 / (air[1] * T0)
    jet = expanded(flow, air, gas, p0)
    blowing = (flow["mdot_kg_s"] > 1e-6) & (jet["speed"] > SLOWEST * c0)
    if blowing.sum() < 2:
        return None
    away = np.asarray(listener, dtype=float) - np.asarray(exit_point, dtype=float)
    r = float(np.linalg.norm(away))
    cos_back = -away[2] / r
    t = flow["t_s"]
    pick = {k: np.where(blowing, v, 1.0) for k, v in jet.items()}
    level = overall(pick["speed"], pick["density"], pick["area"], pick["total_T"], r, cos_back, rho0, c0)
    each = bands(level, pick["speed"], pick["area"], pick["total_T"], cos_back, T0, c0)
    weight = 20 * np.log10(np.abs(a_response(np.array(BANDS_HZ, dtype=float))))
    even = np.arange(t[0], t[-1], 1e-5)

    def loudest(dB):
        power = np.interp(even, t, np.where(blowing, 10 ** (dB / 10), 0))
        n = max(1, min(len(power), round(WINDOW_S / 1e-5)))
        total = np.concatenate([[0], np.cumsum(power)])
        exposure = 10 * np.log10(max(np.trapezoid(power, even), 1e-30))
        return 10 * np.log10(max((total[n:] - total[:-n]).max() / n, 1e-30)), float(exposure)

    dBA, exposure = loudest(10 * np.log10(np.sum(10 ** ((each + weight) / 10), axis=-1)))
    top = int(np.argmax(np.where(blowing, level, -np.inf)))
    return {"level_dB": float(loudest(level)[0]), "level_dBA": float(dBA), "exposure_dBA": exposure,
            "speed_m_s": float(jet["speed"][top]), "total_T_K": float(jet["total_T"][top]),
            "bands_dB": [loudest(each[:, i])[1] for i in range(len(BANDS_HZ))]}
