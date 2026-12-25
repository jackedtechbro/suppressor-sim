"""The crack of a supersonic bullet, from Whitham's theory of weak shocks (Whitham 1952).

The bullet's outline sets the F-function, F(y) = 1/(2 pi) * integral of S''(s) / sqrt(y - s) ds. Far from the path,

    p' = gamma p0 M^2 F(y) / sqrt(2 beta b)        X = y - k sqrt(b) F(y)        k = (gamma + 1) M^4 / (sqrt(2) beta^1.5)

with b the miss distance and X the distance behind the first Mach line. Where that folds over, the shock is placed by
Whitham's equal-area rule, solved here as a minimum: (y - X)^2 / (2 k sqrt(b)) - integral of F.
"""

import numpy as np

from ssim.acoustics.levels import describe

# Slower than this the shocks run too far ahead of the bullet for the theory.
SLOWEST_MACH = 1.05
# The wake narrows behind the base before it settles. Only the tail shock depends on this, not the peak.
WAKE_NECK, WAKE_LENGTH = 0.5, 1.5
STEPS = 200


def _area(outline: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Distance back from the tip and cross-section, with a round cap on a flat tip and a wake behind the base."""
    s, r = np.asarray(outline, dtype=float).T
    tip = r[np.flatnonzero(s == s[-1])[0]]
    base = r[np.flatnonzero(s == s[0])[-1]]
    diameter = 2 * r.max()
    body = (np.diff(s, prepend=-1) > 0) | (r > 0)
    s, r = s[body], r[body]
    back, step = s.max() - s[::-1] + tip, diameter / STEPS
    end = back[-1] + WAKE_LENGTH * diameter
    y = np.arange(0, end + 20 * diameter, step)
    # Steps in the outline are one cell wide.
    radius = np.interp(y, back + np.arange(len(back)) * 1e-9, r[::-1])
    cap = y < tip
    radius[cap] = np.sqrt(np.maximum(2 * tip * y[cap] - y[cap] ** 2, 0))
    wake = y > back[-1]
    radius[wake] = base * (1 - (1 - WAKE_NECK) * np.clip((y[wake] - back[-1]) / (end - back[-1]), 0, 1))
    return y, np.pi * radius**2


def wave(outline, mach: float, miss: float, c0: float = 343.0, p0: float = 101325.0, gamma: float = 1.4) -> tuple[np.ndarray, np.ndarray]:
    """Even clock in s from the front shock's arrival, and sound pressure in Pa, `miss` metres from the bullet's path."""
    y, area = _area(np.asarray(outline))
    h, beta = y[1] - y[0], np.sqrt(mach**2 - 1)
    slope = np.diff(area) / h
    # The square-root singularity is integrated exactly over each cell.
    root = np.sqrt(np.arange(len(y)) * h)
    kernel = 2 * np.diff(root)
    phi = np.concatenate([[0], np.convolve(slope, kernel)[: len(slope)]]) / (2 * np.pi)
    stretch = (gamma + 1) * mach**4 / (np.sqrt(2) * beta**1.5) * np.sqrt(miss)
    # Undisturbed air ahead of the bullet has to be a candidate too.
    lead = np.arange(-len(y), 0) * h
    y, phi = np.concatenate([lead, y]), np.concatenate([np.zeros(len(lead)), phi])
    x = np.linspace(y[0], y[-1] * 0.6, 4000)
    pick = np.argmin((y[None] - x[:, None]) ** 2 / (2 * stretch) - phi[None], axis=1)
    f = (y[pick] - x) / stretch
    f[np.abs(f) * stretch <= h] = 0
    p = gamma * p0 * mach**2 * f / np.sqrt(2 * beta * miss)
    first = np.flatnonzero(p > 0)[0]
    t = (x - x[first]) / (mach * c0)
    clock = np.arange(-2e-4, t[-1], 1e-6)
    return clock, np.interp(clock, t, p, left=0)


def whitham_n_wave(diameter: float, length: float, mach: float, miss: float, c0: float = 343.0, p0: float = 101325.0) -> tuple[float, float]:
    """Peak in Pa and duration in s from the closed far-field formula with its usual shape constants."""
    peak = 0.53 * p0 * diameter * (mach**2 - 1) ** 0.125 / (miss**0.75 * length**0.25)
    return peak, 1.82 * mach * miss**0.25 * diameter / (c0 * (mach**2 - 1) ** 0.375 * length**0.25)


def crack(outline, speed: float, miss: float, c0: float, p0: float) -> dict | None:
    """Levels `miss` metres to the side of the bullet's path, or None for a subsonic bullet.

    The shock runs forward, square to the Mach cone, so it only exists `heard_from_m` or more ahead of where the bullet
    comes out. A microphone level with the muzzle, or the shooter, never gets it directly.
    """
    mach = speed / c0
    if mach < SLOWEST_MACH:
        return None
    t, p = wave(outline, mach, miss, c0, p0)
    levels = describe(t, p)
    tail = t[np.argmin(p)]
    return {"mach": mach, "miss_m": miss, "peak_Pa": float(p.max()), "duration_s": float(tail), "peak_dB": levels["peak_dB"],
            "peak_dBA": levels["peak_dBA"], "bands_dB": levels["bands_dB"], "heard_from_m": miss / np.sqrt(mach**2 - 1)}
