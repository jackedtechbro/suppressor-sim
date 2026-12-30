"""Which grids the solver will make from a case's zones, worked out here so a run can be priced before it starts.

Follows AMReX's own way of making them: tagged blocks, clustered as Berger and Rigoutsos did, then cut to the largest box size.
"""

from dataclasses import dataclass

import numpy as np

# AMReX's own limits: how far from an edge it cuts where there is no gap, and how sharp a change has to be to cut there.
MIN_OFF, STEEP = 2, 2


@dataclass
class Level:
    cell_m: float
    cells: int
    boxes: int
    # Two opposite corners of each part, in m, before the parts are cut to the largest box size.
    corners_m: np.ndarray


def _zone(p: dict[str, str], name: str) -> tuple[str, np.ndarray, int, bool]:
    kind = next(k for k in ("box", "cyl", "sphere") if f"refine.{name}.{k}" in p)
    v = np.array([float(x) for x in p[f"refine.{name}.{kind}"].split()])
    return kind, v, int(p[f"refine.{name}.level"]), bool(int(p.get(f"refine.{name}.until_exit", 0)))


def _tagged(kind: str, v: np.ndarray, low: np.ndarray, n: np.ndarray, dx: float, block: int) -> np.ndarray:
    """The blocks of one level that hold a cell of the zone: Shape::contains in solver/src/Solver.H"""
    pad = dx / 2
    if kind == "box":
        a, b = v[:3], v[3:]
    elif kind == "cyl":
        a, b = np.array([-v[0], -v[0], v[1]]), np.array([v[0], v[0], v[2]])
    else:
        a, b = v[:3] - v[3], v[:3] + v[3]
    first = np.clip(np.floor((a - pad - low) / dx - 0.5).astype(int), 0, n)
    last = np.clip(np.ceil((b + pad - low) / dx + 0.5).astype(int), 0, n)
    if (last <= first).any():
        return np.empty((0, 3), int)
    x, y, z = (low[d] + (np.arange(first[d], last[d]) + 0.5) * dx for d in range(3))
    if kind == "sphere":
        inside = (np.sqrt((x[:, None, None] - v[0]) ** 2 + (y[None, :, None] - v[1]) ** 2 + (z[None, None, :] - v[2]) ** 2) < v[3] + pad)
        at = np.argwhere(inside)
    else:
        along = (z > a[2] - pad) & (z < b[2] + pad)
        if kind == "box":
            flat = ((x > a[0] - pad) & (x < b[0] + pad))[:, None] & ((y > a[1] - pad) & (y < b[1] + pad))[None, :]
        else:
            r = np.hypot(x[:, None], y[None, :])
            flat = (r < v[0] + pad) & ((r > v[3] - pad) if len(v) > 3 else True)
        # A block needs only one cell, so the two directions can be thinned out on their own.
        ij = np.unique((np.argwhere(flat) + first[:2]) // block, axis=0)
        k = np.unique((np.flatnonzero(along) + first[2]) // block)
        return np.column_stack([np.repeat(ij, len(k), axis=0), np.tile(k, len(ij))])
    return np.unique((at + first) // block, axis=0)


def _cut(hist: np.ndarray) -> tuple[int, int]:
    """Where to cut along one direction, and how good a cut it is (0 is best)"""
    n = len(hist)
    if n <= 1:
        return 0, 3
    gaps, middle = np.flatnonzero(hist == 0), n // 2
    if len(gaps):
        past = gaps[gaps > middle]
        return int(past[0] if len(past) else gaps[-1]), 0
    bend = np.zeros(n, int)
    bend[1:-1] = hist[2:] - 2 * hist[1:-1] + hist[:-2]
    at, most = middle, -1
    for i in range(MIN_OFF, n - MIN_OFF):
        jump = abs(int(bend[i - 1]) - int(bend[i]))
        if bend[i - 1] * bend[i] < 0 and jump >= most:
            if jump > most or abs(i - middle) < abs(at - middle):
                at, most = i, jump
    return (at, 1) if most > STEEP else (middle, 2)


def _clusters(tags: np.ndarray, efficiency: float) -> list[tuple[np.ndarray, np.ndarray]]:
    """Boxes of blocks around the tags, each at least this full: (first block, blocks per side)"""
    out, todo = [], [tags]
    while todo:
        t = todo.pop()
        low = t.min(axis=0)
        size = t.max(axis=0) - low + 1
        if len(t) >= efficiency * size.prod():
            out.append((low, size))
            continue
        cuts = [_cut(np.bincount(t[:, d] - low[d], minlength=size[d])) for d in range(3)]
        best, way, shortest = min(c[1] for c in cuts), 0, -1
        for d, (at, how) in enumerate(cuts):
            short = min(at, size[d] - 1 - at)
            if how == best and short >= shortest:
                way, shortest = d, short
        left = t[:, way] - low[way] < cuts[way][0]
        if left.all() or not left.any():
            order = np.lexsort(t.T)
            left = np.zeros(len(t), bool)
            left[order[:len(t) // 2]] = True
        todo += [t[left], t[~left]]
    return out


def levels(p: dict[str, str], bullet_gone: bool = False) -> list[Level]:
    """The grid of a case's inputs. Once the bullet is gone, the zones that were only for it are too."""
    n = np.array([int(v) for v in p["amr.n_cell"].split()])
    low, high = (np.array([float(v) for v in p[f"geometry.prob_{end}"].split()]) for end in ("lo", "hi"))
    base, block = float((high - low)[0] / n[0]), int(p["amr.blocking_factor"])
    largest, efficiency = int(p["amr.max_grid_size"]), float(p["amr.grid_eff"])
    zones = [z for z in (_zone(p, name) for name in p["refine.zones"].split()) if not (bullet_gone and z[3])]
    top = min(int(p["amr.max_level"]), max(z[2] for z in zones))
    half, found, finer = block // 2, [], None
    for coarse in range(top - 1, -1, -1):
        dx, size = base / 2**coarse, n * 2**coarse
        tags = [_tagged(kind, v, low, size, dx, half) for kind, v, level, _ in zones if level > coarse]
        if finer is not None:
            # The next level has to surround the one after it by a cell.
            for first, count in finer:
                a, b = (first * half - 1) // 2 // half, ((first + count) * half) // 2 // half
                tags.append(np.stack(np.meshgrid(*(np.arange(max(a[d], 0), min(b[d], size[d] // half - 1) + 1) for d in range(3)), indexing="ij"), axis=-1).reshape(-1, 3))
        finer = _clusters(np.unique(np.vstack(tags), axis=0), efficiency)
        corners = np.array([np.concatenate([low + first * block * dx / 2, low + (first + count) * block * dx / 2]) for first, count in finer])
        found.append(Level(dx / 2, int(sum(s.prod() for _, s in finer)) * block**3, int(sum(np.ceil(s * block / largest).prod() for _, s in finer)), corners))
    return [Level(base, int(n.prod()), int(np.ceil(n / largest).prod()), np.concatenate([low, high])[None]), *reversed(found)]
