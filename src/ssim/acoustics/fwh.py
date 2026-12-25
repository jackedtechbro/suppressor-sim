"""Carry the solver's recording surface out to a listener with the permeable Ffowcs Williams-Hawkings integral.

The density is replaced by `rho0 + p'/c0^2` (Spalart & Shur 2009), so hot gas crossing the surface isn't taken for sound.
The surface stands still, which leaves Farassat's formulation 1A with three terms:

    4 pi p'(x, t) = d/dt sum [rho0 Un / r + Lr / (c r)] dS + sum [Lr / r^2] dS     at t - r/c
    Un = (1 + p'/(rho0 c0^2)) u.n        Lr = p' n.r + rho0 Un u.r
"""

from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

MAGIC = b"SSIMSRF1"
# How far from the bullet its own pressure field matters, in diameters.
REACH = 3.0


@dataclass
class Surface:
    x: np.ndarray       # [point, 3] m
    n: np.ndarray       # [point, 3] outward
    area: np.ndarray    # [point] m2
    t: np.ndarray       # [frame] s
    p: np.ndarray       # [frame, point] gauge Pa; NaN inside the bullet or metal
    u: np.ndarray       # [frame, point, 3] m/s


def read_surface(path: Path) -> Surface:
    data = Path(path).read_bytes()
    if data[:8] != MAGIC:
        raise ValueError(f"{path}: not a recording surface file")
    n = int(np.frombuffer(data, "<i4", 1, 8)[0])
    points = np.frombuffer(data, "<f4", 7 * n, 12).reshape(n, 7).astype(float)
    frame = np.dtype([("t", "<f8"), ("v", "<f2", (n, 4))])
    start = 12 + 28 * n
    # A stopped run can end in part of a frame.
    frames = np.frombuffer(data, frame, (len(data) - start) // frame.itemsize, start)
    if len(frames) < 8:
        raise ValueError(f"{path}: only {len(frames)} frames recorded")
    # A restarted run writes some times twice.
    frames = frames[np.unique(frames["t"], return_index=True)[1]]
    values = frames["v"].astype(np.float32)
    return Surface(points[:, :3], points[:, 3:6], points[:, 6], frames["t"].copy(), values[:, :, 0] * 10, values[:, :, 1:])


def write_surface(path: Path, s: Surface) -> None:
    """The solver's own format, for tests and mock runs."""
    with open(path, "wb") as file:
        file.write(MAGIC + np.int32(len(s.x)).tobytes())
        file.write(np.column_stack([s.x, s.n, s.area]).astype("<f4").tobytes())
        for t, p, u in zip(s.t, s.p, s.u):
            file.write(np.float64(t).tobytes() + np.column_stack([p / 10, u]).astype("<f2").tobytes())


def cylinder(radius: float, z0: float, z1: float, spacing: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Points, outward normals and areas of a closed cylinder, laid out like the solver's."""
    nz, nr = max(1, round((z1 - z0) / spacing)), max(1, round(radius / spacing))
    dz, dr, rows = (z1 - z0) / nz, radius / nr, []

    def ring(r, z, normal, area):
        count = 4 * max(1, round(2 * np.pi * r / spacing / 4))
        a = 2 * np.pi * (np.arange(count) + 0.5) / count
        side = normal == 0
        rows.append(np.column_stack([r * np.cos(a), r * np.sin(a), np.full(count, z), side * np.cos(a), side * np.sin(a),
                                     np.full(count, normal), np.full(count, area / count)]))

    for k in range(nz):
        ring(radius, z0 + (k + 0.5) * dz, 0, 2 * np.pi * radius * dz)
    for k in range(nr):
        for z, normal in ((z0, -1), (z1, 1)):
            ring((k + 0.5) * dr, z, normal, np.pi * dr * dr * (2 * k + 1))
    points = np.vstack(rows)
    return points[:, :3], points[:, 3:6], points[:, 6]


def without_barrel(s: Surface, barrel_radius: float) -> Surface:
    """Close the surface around the barrel: its metal and the gas inside it send no sound through the back cap."""
    back = (s.n[:, 2] < -0.5) & (np.hypot(s.x[:, 0], s.x[:, 1]) < barrel_radius)
    return replace(s, x=s.x[~back], n=s.n[~back], area=s.area[~back], p=s.p[:, ~back], u=s.u[:, ~back])


def without_bullet(s: Surface, nose: np.ndarray, base: np.ndarray, diameter: float) -> Surface:
    """Leave out the bullet's crossing of the front cap. `nose` and `base` are its ends in m, one per frame.

    The air it pushes aside moves with it and makes no sound until it is supersonic, but this integral would hear the crossing
    as a click as loud as a good can. So the disc the bullet disturbs keeps a straight line in time across those moments.
    """
    front = s.n[:, 2] > 0.5
    cap = s.x[front, 2].max()
    disc = np.flatnonzero(front & (np.hypot(s.x[:, 0], s.x[:, 1]) < REACH * diameter))
    during = (nose > cap - REACH * diameter) & (base < cap + REACH * diameter)
    p, u = s.p.copy(), s.u.copy()
    if during.any() and not during.all():
        kept = np.flatnonzero(~during)
        after = np.clip(np.searchsorted(kept, np.flatnonzero(during)), 1, len(kept) - 1)
        i, j = kept[after - 1], kept[after]
        share = np.clip((s.t[during] - s.t[i]) / (s.t[j] - s.t[i]), 0, 1).astype(np.float32)[:, None]
        p[np.ix_(during, disc)] = p[np.ix_(i, disc)] * (1 - share) + p[np.ix_(j, disc)] * share
        u[np.ix_(during, disc)] = u[np.ix_(i, disc)] * (1 - share[..., None]) + u[np.ix_(j, disc)] * share[..., None]
    # What is still missing is metal.
    return replace(s, p=np.nan_to_num(p), u=np.nan_to_num(u))


def radiate(s: Surface, listener: np.ndarray, rho0: float, c0: float) -> tuple[np.ndarray, np.ndarray]:
    """Even clock in s (the solver's) and sound pressure in Pa, up to the last instant every point still contributes to."""
    dt = float(np.median(np.diff(s.t)))
    t = np.arange(s.t[0], s.t[-1], dt)
    after = np.clip(np.searchsorted(s.t, t, side="right"), 1, len(s.t) - 1)
    share = ((t - s.t[after - 1]) / (s.t[after] - s.t[after - 1])).astype(np.float32)[:, None]
    even = lambda q: q[after - 1] * (1 - share) + q[after] * share  # noqa: E731

    away = np.asarray(listener, dtype=float) - s.x
    r = np.linalg.norm(away, axis=1)
    away = away / r[:, None]
    p = even(s.p)
    un = even(np.einsum("tpd,pd->tp", s.u, s.n.astype(np.float32)))
    ur = even(np.einsum("tpd,pd->tp", s.u, away.astype(np.float32)))
    flux = (rho0 + p / c0**2) * un
    load = p * np.sum(s.n * away, axis=1) + flux * ur
    rate = (flux + load / c0) * (s.area / r)
    near = load * (s.area / r**2)

    # Each point's history arrives r/c later. Cubic interpolation keeps 16 kHz intact at the solver's 5 us frames.
    delay = r / (c0 * dt)
    whole = np.floor(delay).astype(int)
    first = whole.min()
    x = delay - whole
    # The value at time m comes from source samples m - whole - k, a distance x - k away.
    weights = {
        -1: -x * (1 - x) * (2 - x) / 6,
        0: (1 - x) * (1 + x) * (2 - x) / 2,
        1: x * (1 + x) * (2 - x) / 2,
        2: -x * (1 - x) * (1 + x) / 6,
    }
    size = len(t) + whole.max() - first + 4
    a, b = np.zeros(size), np.zeros(size)
    for shift in np.unique(whole):
        group = whole == shift
        for k, w in weights.items():
            start = shift - first + k + 1
            a[start:start + len(t)] += rate[:, group] @ w[group]
            b[start:start + len(t)] += near[:, group] @ w[group]
    slope = np.gradient(a, dt)
    slope[2:-2] = (8 * (a[3:-1] - a[1:-3]) - (a[4:] - a[:-4])) / (12 * dt)
    out = (slope + b) / (4 * np.pi)
    clock = t[0] + (np.arange(size) + first - 1) * dt
    valid = slice(4, len(t) - 4)
    return clock[valid], out[valid]
