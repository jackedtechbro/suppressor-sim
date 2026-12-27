"""Would a printed plastic can hold? A screening estimate from chamber pressures and wall temperatures, not a safety rating.

Each chamber's tube is a thick-walled cylinder, each baffle and cap a flat ring or a cone clamped at its outer edge, and the
thread shears at its root. Everything is held to the strength across the layers, the weakest way to pull a printed part.
"""

from dataclasses import dataclass

import numpy as np

from ssim.thermal.model import Heating, Material, Rings, ShotHeat

LABEL = "A screening estimate, not a safety rating"
# Allowances set by judgment, not from data.
WORST = {"powder": 1.04, "gas": 1.08, "heat": 1.25, "strength": 0.90}
PASS, FAIL = 2.0, 1.0
POISSON = 0.38
SHEAR = 0.5
# Pull along a shell at a clamped edge over the pull around it: half from pressure, the rest from bending.
EDGE = 0.5 + np.sqrt(3 / (1 - POISSON**2))
# Share of the thread's cylinder that metal or plastic fills at the major diameter.
THREAD_FILL = 0.75
SLICES = 24
# Rounds at 80 % of strength and how fast they grow as the load drops, from upright bars: ULTEM 9085 and Nylon 12CF.
ROUNDS_CURVES = {"plain": (1148, 4.5), "carbon": (40479, 4.6)}
MOST_CYCLES = 1_000_000


@dataclass
class Loads:
    """Triangles in m, chambers as in geometry.json, pressure above the outside air as [chamber, time] in Pa."""

    triangles: np.ndarray
    chambers: list[dict]
    t: np.ndarray
    p: np.ndarray
    force_N: float | None = None
    # Major diameter and both ends, in m.
    thread: tuple[float, float, float] | None = None


@dataclass
class Part:
    name: str
    kind: str
    thickness: float
    # Peak stress at room temperature in Pa, per material.
    stress: object
    pressure: float
    cells: np.ndarray


class Slice:
    """The can cut along a half plane through the bore: segments as [n, 2 ends, (r, z)] and the triangles' normals."""

    def __init__(self, triangles: np.ndarray, angle: float):
        c, s = np.cos(angle), np.sin(angle)
        along, across, z = triangles[..., 0] * c + triangles[..., 1] * s, triangles[..., 1] * c - triangles[..., 0] * s, triangles[..., 2]
        side = across >= 0
        cut = side.any(axis=1) & ~side.all(axis=1)
        q, across, side = np.stack([along, z], axis=-1)[cut], across[cut], side[cut]
        # The corner alone on its side; both cut edges meet there.
        alone = np.argmax(side == (side.sum(axis=1) == 1)[:, None], axis=1)
        n = np.arange(len(q))
        ends = []
        for step in (1, 2):
            other = (alone + step) % 3
            w = across[n, alone] / (across[n, alone] - across[n, other])
            ends.append(q[n, alone] + w[:, None] * (q[n, other] - q[n, alone]))
        t = triangles[cut]
        normal = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-30)[:, None]
        self.ends, self.normal = np.stack(ends, axis=1), np.column_stack([normal[:, 0] * c + normal[:, 1] * s, normal[:, 2]])

    def solid(self, axis: int, at: float) -> list[tuple[float, float, float]]:
        """Start, end and thickness square to the surface of the metal along a line at r (axis 0) or z (axis 1)."""
        a, b = self.ends[:, 0], self.ends[:, 1]
        hit = (a[:, axis] < at) != (b[:, axis] < at)
        a, b, slope = a[hit], b[hit], self.normal[hit, 1 - axis]
        where = a[:, 1 - axis] + (at - a[:, axis]) / (b[:, axis] - a[:, axis]) * (b[:, 1 - axis] - a[:, 1 - axis])
        out, depth, start = [], 0, None
        for i in np.argsort(where, kind="stable"):
            if axis == 1 and where[i] < 0:
                depth += 1 if slope[i] < 0 else -1
                start = (0.0, 1.0) if depth else None
                continue
            if slope[i] < 0:
                depth += 1
                start = (where[i], -slope[i]) if depth == 1 else start
            else:
                depth -= 1
                if depth == 0 and start:
                    out.append((start[0], where[i], (where[i] - start[0]) * min(start[1], slope[i])))
        return [s for s in out if s[1] - s[0] > 1e-5]


def tube_stress(p, inner: float, outer: float):
    """Largest pull in a closed cylinder under pressure inside (Lamé): around it, at the inner face."""
    return p * (outer**2 + inner**2) / (outer**2 - inner**2)


def plate_stress(p, outer: float, hole: float, thickness: float, nu: float = POISSON):
    """Largest bending stress in a flat ring under even pressure, clamped outside and free at the hole."""
    r = np.linspace(hole, outer, 200)
    # Slope = one r + two / r + load; the stiffness cancels.
    load = r**3 / 16 - hole**2 * r * np.log(r) / 4
    d_load = 3 * r**2 / 16 - hole**2 * (np.log(r) + 1) / 4
    a = [[outer, 1 / outer], [1 + nu, (nu - 1) / hole**2]]
    one, two = np.linalg.solve(a, [-load[-1], -(d_load[0] + nu * load[0] / hole)])
    slope, d_slope = one * r + two / r + load, one - two / r**2 + d_load
    moment = max(np.abs(d_slope + nu * slope / r).max(), np.abs(slope / r + nu * d_slope).max())
    return 6 * moment * p / thickness**2


def cone_stress(p, outer: float, thickness: float, flatness: float):
    """Largest stress in a cone under even pressure, at its clamped outer edge. `flatness` is 1 for a flat plate, 0 for a tube."""
    return EDGE * p * outer / (thickness * np.sqrt(max(1 - flatness**2, 1e-12)))


def peak_response(t: np.ndarray, p: np.ndarray, hertz: float) -> float:
    """Highest load a part that rings at `hertz` feels, undamped: up to twice the pressure when it arrives at once."""
    fine = np.linspace(t[0], t[-1], int(np.clip((t[-1] - t[0]) * hertz * 40, len(t), 400_000)))
    w, load = 2 * np.pi * hertz, np.interp(fine, t, p)
    turning = load * np.exp(-1j * w * (fine - fine[0]))
    total = np.concatenate([[0], np.cumsum((turning[1:] + turning[:-1]) / 2 * np.diff(fine))])
    ringing = w * np.imag(np.exp(1j * w * (fine - fine[0])) * total)
    return float(max(np.abs(ringing).max(), np.abs(p).max()))


def _thin(values: list[tuple]) -> tuple:
    """The entry a tenth of the way up from the thinnest; thickness comes first."""
    return sorted(values)[len(values) // 10]


def find_parts(loads: Loads, body: Rings) -> list[Part]:
    # Off the symmetry planes, so no slice runs along an edge.
    cuts = [Slice(loads.triangles, a) for a in np.arange(SLICES) * 2 * np.pi / SLICES + 0.0137]
    ch = [{k: c[k] / 1e3 for k in ("z_from_mm", "z_to_mm", "gas_from_mm", "gas_to_mm", "bore_mm")} | {"id": c["id"]} for c in loads.chambers]
    out, inner = [], []

    def ring(E, m, r):
        return np.sqrt(E * 1e6 / m.density) / (2 * np.pi * r)

    def plate(E, m, r, t):
        return 10.22 / (2 * np.pi * r**2) * np.sqrt(E * 1e6 * t**2 / (12 * (1 - POISSON**2) * m.density))

    def add_plate(name, kind, p, outer, hole, t, flatness, cells):
        def stress(m):
            load = peak_response(loads.t, p, plate(m.strength["stiffness_MPa"], m, outer, t))
            return min(plate_stress(load, outer, hole, t), cone_stress(load, outer, t, flatness))
        out.append(Part(name, kind, t, stress, float(np.abs(p).max()), cells))

    for c, p in zip(ch, loads.p):
        walls = []
        for z in np.arange(c["z_from_mm"] + 5e-4, c["z_to_mm"], 1e-3):
            for cut in cuts:
                if found := cut.solid(1, z):
                    walls.append((found[-1][2], found[-1][1]))
        if not walls:
            raise ValueError(f"found no wall around chamber {c['id']}")
        t, outer = _thin(walls)
        inside = max(outer - t, 1e-4)
        inner.append(inside)
        cells = (body.z >= c["z_from_mm"]) & (body.z < c["z_to_mm"]) & (body.r >= inside - 5e-4)
        out.append(Part(f"{c['id']} tube", "tube", t, lambda m, p=p, a=inside, b=outer: tube_stress(
            peak_response(loads.t, p, ring(m.strength["stiffness_MPa"], m, (a + b) / 2)), a, b), float(p.max()), cells))

    def across(hole, edge, pick):
        """Thickness, edge radius and flatness of a baffle or cap, from lines along the bore between the hole and the wall."""
        rows = []
        for r in np.linspace(hole + 5e-4, edge - 5e-4, 16):
            found = [(s[2], s) for cut in cuts if (s := pick(cut.solid(0, r)))]
            if found:
                rows.append((r, float(np.median([f[0] for f in found])), _thin(found)[0], float(np.median([s[2] / (s[1] - s[0]) for _, s in found]))))
        if not rows:
            return None
        base = np.percentile([r[1] for r in rows], 25)
        # A wall along the bore holds the plate from there on.
        held = [r for r, typical, *_ in rows if typical > 3 * base and r > hole + 2e-3]
        edge = min(held, default=edge)
        rows = [row for row in rows if row[0] <= edge]
        return _thin([(row[2],) for row in rows])[0], edge, float(np.median([row[3] for row in rows]))

    def between(low, high):
        def pick(found):
            near = [(min(s[1], high) - max(s[0], low), s) for s in found]
            best = max(near, default=(0, None))
            return best[1] if best[0] > 0 else None
        return pick

    for i in range(len(ch) - 1):
        low, high = ch[i + 1]["gas_from_mm"] - 1e-3, max(ch[i]["gas_to_mm"], ch[i + 1]["gas_from_mm"]) + 1e-3
        hole, edge = ch[i]["bore_mm"] / 2, min(inner[i], inner[i + 1])
        if found := across(hole, edge, between(low, high)):
            cells = (body.z > low) & (body.z < high) & (body.r < found[1])
            add_plate(f"{ch[i]['id']}–{ch[i + 1]['id']} baffle", "baffle", loads.p[i] - loads.p[i + 1], found[1], hole, found[0], found[2], cells)

    major, start, end = loads.thread or (ch[0]["bore_mm"], None, None)
    for name, at, hole, pick, cells in (
        ("Rear cap", 0, major / 2, lambda s: s[0] if s else None, body.z < ch[0]["gas_from_mm"]),
        ("Front cap", -1, ch[-1]["bore_mm"] / 2, lambda s: s[-1] if s else None, body.z >= ch[-1]["gas_to_mm"]),
    ):
        if inner[at] - hole > 2e-3 and cells.any() and (found := across(hole, inner[at], pick)):
            add_plate(name, "cap", loads.p[at], found[1], hole, found[0], found[2], cells & (body.r < found[1]))
    if loads.thread:
        force = loads.force_N or float(loads.p[0].max()) * np.pi * inner[0] ** 2
        cells = (body.z >= start) & (body.z <= end) & (body.r < major / 2 + 3e-3)
        # The can may stop short of the barrel's shoulder.
        length = min(end, body.z.max()) - max(start, body.z.min())
        if length > 1e-3 and cells.any():
            shear = force / (np.pi * major * length * THREAD_FILL)
            out.append(Part("Thread", "thread", major / 2, lambda m: shear, float(loads.p[0].max()), cells))
    return [p for p in out if p.cells.any()]


def _left(parts: list[Part], body: Rings, heat: ShotHeat, m: Material, rounds: int, gap: float, ambient: float) -> tuple[np.ndarray, np.ndarray]:
    """Share of strength left in each part just after each shot, and its mean temperature, as [round, part]."""
    model, share, warm = Heating(body, m, ambient), [], []
    table = np.array(m.strength["left"], dtype=float).T
    for _ in range(rounds):
        model.shot(heat)
        left = np.interp(model.T, *table)
        share.append([np.average(left[p.cells], weights=body.volume[p.cells]) for p in parts])
        warm.append([np.average(model.T[p.cells], weights=body.volume[p.cells]) for p in parts])
        model.rest(gap, int(np.clip(np.ceil(gap / 2), 1, 12)))
    return np.array(share), np.array(warm)


def rounds_to_crack(load: float, curve: str) -> int:
    """Rough, from bars pulled at `load` times their strength."""
    if load >= 1:
        return 0
    at80, slope = ROUNDS_CURVES[curve]
    return int(min(at80 * (0.8 / max(load, 1e-3)) ** slope, MOST_CYCLES))


def verdict(margin: float) -> str:
    return "fail" if margin < FAIL else "tight" if margin < PASS else "pass"


def _judged(m: Material, parts: list[Part], full, stress, left, warm, margin, worst) -> dict:
    """One material over a string; the last four are [round, part]."""
    rows = []
    for i, p in enumerate(parts):
        at, low = int(np.argmin(margin[:, i])), float(worst[:, i].min())
        broke = np.flatnonzero(worst[:, i] < FAIL)
        rows.append({
            "name": p.name, "kind": p.kind, "verdict": verdict(low), "margin": round(float(margin[at, i]), 2), "worst_margin": round(low, 2),
            "fails_at_round": int(broke[0]) + 1 if len(broke) else None, "stress_MPa": round(float(stress[i]), 2),
            "strength_MPa": round(float(full[i] * left[at, i]), 2), "wall_K": round(float(warm[at, i]), 1),
            "pressure_MPa": round(p.pressure / 1e6, 3), "thickness_mm": None if p.kind == "thread" else round(p.thickness * 1e3, 2),
        })
    weak = min(range(len(rows)), key=lambda i: worst[:, i].min())
    fails = [r["fails_at_round"] for r in rows if r["fails_at_round"]]
    return {
        "material": m.name, "verdict": rows[weak]["verdict"], "margin": min(r["margin"] for r in rows), "worst_margin": rows[weak]["worst_margin"],
        "weakest": rows[weak]["name"], "fails_at_round": min(fails, default=None), "parts": rows,
        "rounds_to_crack": rounds_to_crack(1 / max(min(r["margin"] for r in rows), 1e-6), m.strength["rounds_curve"]),
        "rounds_to_crack_rough": True, "estimated": [e for e in m.estimated if e.startswith("strength")],
    }


def strength(loads: Loads, body: Rings, heat: ShotHeat, chosen: list[Material], rounds_per_min: float, rounds: int, ambient: float, counts: tuple[int, ...] = ()) -> dict | None:
    """None when no chosen material has strength data. `by_rounds` holds the materials again for strings of each of `counts` rounds."""
    chosen = [m for m in chosen if m.strength]
    if not chosen:
        return None
    parts, gap = find_parts(loads, body), 60 / rounds_per_min
    hotter = ShotHeat(heat.energy * WORST["heat"], heat.per_K * WORST["heat"], heat.wall)
    harder, most, out = WORST["powder"] * WORST["gas"], max(rounds, *counts, 1), {n: {} for n in (rounds, *counts)}
    for m in chosen:
        full = m.strength["MPa"] * np.array([SHEAR if p.kind == "thread" else 1.0 for p in parts])
        stress = np.array([p.stress(m) for p in parts]) / 1e6
        left, warm = _left(parts, body, heat, m, most, gap, ambient)
        margin = full * left / stress
        worst = full * WORST["strength"] * _left(parts, body, hotter, m, most, gap, ambient)[0] / (stress * harder)
        for n in out:
            out[n][m.id] = _judged(m, parts, full, stress, left[:n], warm[:n], margin[:n], worst[:n])
    return {"label": LABEL, "rounds": rounds, "rounds_per_min": rounds_per_min, "ambient_K": ambient, "worst_case": WORST,
            "pass_from": PASS, "fail_below": FAIL, "rounds_to_crack_most": MOST_CYCLES, "materials": out[rounds], "by_rounds": {str(n): out[n] for n in counts}}
