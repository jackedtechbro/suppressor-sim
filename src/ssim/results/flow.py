"""Turn a run's 3D fields and meshes into the flow data the 3D view draws. Lengths in mm, times in ms after the bullet leaves."""

import base64
import gzip

import numpy as np
import trimesh

from ssim.results.run import Run, read_field

MOMENTS_MS = (0.5, 1, 1.5, 2, 3, 4, 5)
SECTION_END_MS = 3.0
SECTION_TOP_KPA = 2500
SPEED_SCALE = 950
SEEDS = 2400
PATH_STEP = 2e-6
PATH_SPACING = 0.0011


def packed(data: bytes) -> str:
    return base64.b64encode(gzip.compress(data, 9, mtime=0)).decode()


def triangles(path, shift_mm: float = 0.0) -> np.ndarray:
    found = np.asarray(trimesh.load(path, process=False, force="mesh").triangles, dtype=float)
    return found + [0, 0, shift_mm]


def stl_bytes(tris: np.ndarray) -> bytes:
    out = np.zeros(len(tris), np.dtype([("normal", "<f4", 3), ("v", "<f4", (3, 3)), ("attribute", "<u2")]))
    out["v"] = tris
    return bytes(80) + len(tris).to_bytes(4, "little") + out.tobytes()


def section(tris: np.ndarray, y0: float = 0.0137) -> list[list[float]]:
    """Closed outlines of the cut at y0, as [x, z, x, z, ...]. Just off the axis, so the cut misses the vertices there."""
    y = tris[:, :, 1] - y0
    links: dict[tuple, list[tuple]] = {}
    for tri, side in zip(tris[(y.min(1) < 0) & (y.max(1) >= 0)], y[(y.min(1) < 0) & (y.max(1) >= 0)]):
        ends = []
        for i in range(3):
            j = (i + 1) % 3
            if (side[i] < 0) != (side[j] < 0):
                at = tri[i] + (tri[j] - tri[i]) * side[i] / (side[i] - side[j])
                ends.append((round(float(at[0]), 3) + 0.0, round(float(at[2]), 3) + 0.0))
        if len(ends) == 2 and ends[0] != ends[1]:
            links.setdefault(ends[0], []).append(ends[1])
            links.setdefault(ends[1], []).append(ends[0])
    loops = []
    for first in links:
        while links[first]:
            loop, at = [first], first
            while links[at]:
                after = links[at].pop()
                links[after].remove(at)
                if after == first:
                    break
                loop.append(after)
                at = after
            if len(loop) > 2:
                loops.append([v for point in loop for v in point])
    return loops


def volume(run: Run, fields: list, can_radius: float | None) -> dict:
    """Velocity on the solver's own grid at the frames nearest the moments the timeline offers."""
    chosen = sorted({min(fields, key=lambda f: abs(f[0] * 1e3 - moment)) for moment in MOMENTS_MS})
    frames = []
    for _, path in chosen:
        corner, h, values = read_field(path)
        nz, ny, nx = values.shape[1:]
        reach = (nx - 1) / 2 * h
        if nx != ny or np.abs(corner[:2] + nx / 2 * h).max() > h / 100:
            raise ValueError(f"{path}: the 3D box must be square and centred on the bore")
        if can_radius:
            axis = -reach + h * np.arange(nx)
            z = corner[2] + h * (np.arange(nz) + 0.5)
            beside = (np.hypot(axis[:, None], axis) >= can_radius)[None] & (z <= run.exit_z)[:, None, None]
            values[:, beside] = np.nan
        frames.append(values[:3])
    top = max(SPEED_SCALE, int(np.ceil(max(np.nanmax(np.abs(f)) for f in frames))))
    out = []
    for frame in frames:
        code = np.round(np.sign(frame) * np.sqrt(np.abs(frame) / top) * 127)
        out.append(packed(np.where(np.isnan(code), -128, code).astype(np.int8).tobytes()))
    return {"times": [round(t * 1e3, 2) for t, _ in chosen], "u": out, "max": top, "n": nx, "nz": nz,
            "R": round(reach * 1e3, 4), "z0": round((corner[2] + h / 2 + run.shift) * 1e3, 4), "h": round(h * 1e3, 5)}


def mid_plane(run: Run, fields: list) -> dict:
    """u, w and gauge pressure as [time, x, z] on y = 0, up to the end of the section view."""
    before = [f for f in fields if f[0] <= 1e-9][-1:]
    kept = before + [f for f in fields if 1e-9 < f[0] <= SECTION_END_MS / 1e3 + 1e-5]
    if len(kept) < 2:
        raise ValueError(f"{run.path}: fewer than two 3D field files in the first {SECTION_END_MS:g} ms")
    planes = []
    for _, path in kept:
        corner, h, values = read_field(path)
        # y = 0 is a cell face, so average the two rows beside it where both hold gas.
        a, b = values[:, :, (values.shape[2] - 1) // 2], values[:, :, values.shape[2] // 2]
        planes.append(np.where(np.isnan(a), b, np.where(np.isnan(b), a, (a + b) / 2)))
    u, _, w, p = np.stack(planes, 1).transpose(0, 1, 3, 2)
    return {"t": np.array([t for t, _ in kept]), "x0": corner[0] + h / 2, "z0": corner[2] + h / 2, "h": h,
            "u": u, "w": w, "p": p - run.ambient_Pa}


def pressure_section(plane: dict, shift: float) -> dict:
    kpa, gas = np.nan_to_num(plane["p"] / 1e3), ~np.isnan(plane["p"])
    # Cells behind thin walls take their neighbours' value so the picture can be smoothed; the part is drawn on top.
    for _ in range(3):
        total, count = np.zeros_like(kpa), np.zeros(kpa.shape, int)
        for axis, step in ((1, 1), (1, -1), (2, 1), (2, -1)):
            near = np.roll(gas, step, axis)
            total += np.roll(kpa, step, axis) * near
            count += near
        new = ~gas & (count > 0)
        kpa[new] = total[new] / count[new]
        gas |= new
    code = np.sign(kpa) * np.log10(1 + np.abs(kpa)) / np.log10(1 + SECTION_TOP_KPA) * 127
    _, nx, nz = kpa.shape
    return {"nx": nx, "nz": nz, "x0": round(plane["x0"] * 1e3, 4), "z0": round((plane["z0"] + shift) * 1e3, 4),
            "h": round(plane["h"] * 1e3, 5), "times": [round(t * 1e3, 3) for t in plane["t"].tolist()],
            "p": packed(np.clip(np.round(code), -127, 127).astype(np.int8).tobytes())}


def gas_paths(plane: dict, shift: float, bore_radius: float, seeds: int = SEEDS) -> dict:
    """Follow gas in the mid-plane. Rows of int16: x and z in 0.01 mm, t in 0.0001 ms, speed in 0.05 m/s, unused."""
    t, h, gas = plane["t"], plane["h"], ~np.isnan(plane["u"])
    speed = np.nan_to_num(np.hypot(plane["u"], plane["w"]))
    flow = np.stack([np.nan_to_num(plane["u"]), np.nan_to_num(plane["w"])])
    size, end = gas.shape, min(t[-1], SECTION_END_MS / 1e3)

    def place(x, z, when):
        return np.interp(when, t, np.arange(size[0])), (x - plane["x0"]) / h, (z - plane["z0"]) / h

    def inside(x, z, when):
        at = [np.rint(v).astype(int) for v in place(x, z, when)]
        ok = np.all([(v >= 0) & (v < n) for v, n in zip(at, size)], axis=0) & (np.abs(z + shift) < 0.32)
        ok[ok] = gas[tuple(v[ok] for v in at)]
        return ok

    def velocity(x, z, when):
        at = [np.clip(v, 0, n - 1.001) for v, n in zip(place(x, z, when), size)]
        low = [v.astype(int) for v in at]
        total, weight = np.zeros((2, len(x))), np.zeros(len(x))
        for corner in np.ndindex(2, 2, 2):
            cell = tuple(i + c for i, c in zip(low, corner))
            w = gas[cell] * np.prod([v - i if c else 1 - v + i for v, i, c in zip(at, low, corner)], axis=0)
            total += flow[(slice(None), *cell)] * w
            weight += w
        return total / np.maximum(weight, 1e-6)

    rng = np.random.default_rng(4)
    # Half the seeds come up the bore over time, half start where gas already moves.
    n = seeds // 2
    x = np.linspace(-0.93, 0.93, 13)[np.arange(n) % 13] * bore_radius
    z = np.full(n, plane["z0"] + h)
    start = np.sort(rng.random(n) ** 1.35 * end * 0.92)
    i = (rng.random(200 * n) ** 1.3 * size[0] * 0.95).astype(int)
    j, k = rng.integers(0, size[1], len(i)), rng.integers(0, size[2], len(i))
    moving = np.flatnonzero((t[i] >= 0) & (rng.random(len(i)) < np.clip((speed[i, j, k] - 12) / 90, 0, 1)))[:seeds - n]
    x = np.r_[x, plane["x0"] + h * j[moving]]
    z = np.r_[z, plane["z0"] + h * k[moving]]
    start = np.r_[start, t[i[moving]]]
    life = np.where(np.arange(len(x)) < n, 0.0011, 0.0005)

    when, last, alive = start.copy(), np.full((2, len(x)), 9.0), inside(x, z, start)
    owner, rows = [], []
    while alive.any():
        a = np.flatnonzero(alive)
        now = velocity(x[a], z[a], when[a])
        far = np.hypot(x[a] - last[0, a], z[a] - last[1, a]) > PATH_SPACING
        b = a[far]
        owner.append(b)
        rows.append(np.stack([x[b] * 1e5, (z[b] + shift) * 1e5, when[b] * 1e7, np.hypot(*now[:, far]) * 20, 0 * x[b]], 1))
        last[:, b] = x[b], z[b]
        half = velocity(x[a] + now[0] * PATH_STEP / 2, z[a] + now[1] * PATH_STEP / 2, when[a] + PATH_STEP / 2)
        x[a] += half[0] * PATH_STEP
        z[a] += half[1] * PATH_STEP
        when[a] += PATH_STEP
        alive[a] = inside(x[a], z[a], when[a]) & (when[a] < end) & (when[a] - start[a] < life[a])
    if not owner:
        return {"n": [], "d": packed(b"")}
    owner, rows = np.concatenate(owner), np.concatenate(rows)
    order = np.argsort(owner, kind="stable")
    counts = np.bincount(owner, minlength=len(x))
    order = order[(counts >= 6)[owner[order]]]
    return {"n": counts[counts >= 6].tolist(),
            "d": packed(np.clip(np.round(rows[order]), -32000, 32000).astype("<i2").tobytes())}


def can_peak(run: Run, fields: list, can_radius: float) -> dict | None:
    """Highest absolute pressure between the muzzle and the exit in any 3D frame, and where and when."""
    best = None
    for t, path in fields:
        corner, h, values = read_field(path)
        x, y, z = (c + h * (np.arange(n) + 0.5) for c, n in zip(corner, values.shape[:0:-1]))
        inside = (np.hypot(y[:, None], x) < can_radius)[None] & ((z > run.muzzle) & (z < run.exit_z))[:, None, None]
        p = np.where(inside & ~np.isnan(values[3]), values[3], -np.inf)
        at = np.unravel_index(np.argmax(p), p.shape)
        if np.isfinite(p[at]) and (best is None or p[at] > best["Pa"]):
            best = {"Pa": float(p[at]), "t": t, "z": float(z[at[0]])}
    return best


def flow_data(run: Run) -> tuple[dict, dict | None]:
    """The flow entry for a results file, and the peak in the can."""
    fields = run.files("field")
    if not fields:
        raise FileNotFoundError(f"{run.path}: no 3D field files; run the solver with field.dt set")
    shift = run.shift * 1e3
    barrel = triangles(run.path / "geometry/barrel.stl", shift)
    can = triangles(run.can_stl, shift) if run.can_stl else None
    radius = float(np.hypot(can[..., 0], can[..., 1]).max()) / 1e3 if can is not None else None
    plane = mid_plane(run, fields)
    data = {
        "vol": volume(run, fields, radius), "sec": pressure_section(plane, run.shift),
        "paths": gas_paths(plane, run.shift, run.geometry["barrel_bore_mm"] / 2e3),
        "loops": {"can": section(can) if can is not None else [], "barrel": section(barrel)},
        "barrel": packed(stl_bytes(barrel)),
    }
    if can is not None:
        data["can"] = packed(stl_bytes(can))
    return data, can_peak(run, fields, radius) if radius else None
