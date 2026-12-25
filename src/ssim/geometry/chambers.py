"""Split the gas inside a can into the blast chamber and the baffle chambers, and measure each one."""

import numpy as np
from scipy import ndimage, sparse
from scipy.spatial import cKDTree

from ssim.geometry.mesh import Mesh, Profile

CELL_MM = 0.4
MAX_CELLS = 12_000_000
# A gap narrower than this that links two chambers is a passage, not part of either.
PASSAGE_GAP_MM = 3.2
# How far into a passage to look for the narrowest part of an opening.
OPENING_DEPTH_MM = 4.0
SECTORS = 24


class Grid:
    """Cell centers over the part's box. The offsets keep columns off vertices at round coordinates."""

    def __init__(self, mesh: Mesh, cell: float):
        low, high = mesh.vertices.min(axis=0), mesh.vertices.max(axis=0)
        self.h = max(cell, float(np.prod(high - low + 4 * cell) / MAX_CELLS) ** (1 / 3))
        self.low = low - 1.5 * self.h + np.array([0.00137, 0.00271, 0.0]) * self.h
        self.n = np.ceil((high - self.low) / self.h).astype(int) + 2
        self.x, self.y, self.z = (self.low[i] + (np.arange(self.n[i]) + 0.5) * self.h for i in range(3))
        self.r = np.hypot(*np.meshgrid(self.x, self.y, indexing="ij"))

    def k(self, z: float) -> int:
        return int(np.clip((z - self.low[2]) // self.h, 0, self.n[2] - 1))


def fill(mesh: Mesh, grid: Grid) -> np.ndarray:
    """Which cell centers are solid. Overlapping bodies count as one."""
    t = mesh.triangles
    p = (t[:, :, :2] - grid.low[:2]) / grid.h - 0.5
    first = np.maximum(np.ceil(p.min(axis=1)), 0).astype(int)
    last = np.minimum(np.floor(p.max(axis=1)), grid.n[:2] - 1).astype(int)
    span = np.maximum(last - first + 1, 0)
    count = span.prod(axis=1)
    steps = np.zeros(grid.n + np.array([0, 0, 1]), dtype=np.int16)
    for chunk in np.array_split(np.arange(len(t)), max(1, int(count.sum() // 3_000_000) + 1)):
        c = count[chunk]
        which = np.repeat(chunk, c)
        nth = np.arange(c.sum()) - np.repeat(np.cumsum(c) - c, c)
        wide = np.maximum(span[which, 1], 1)
        i, j = first[which, 0] + nth // wide, first[which, 1] + nth % wide
        d = p[which] - np.stack([i, j], axis=1)[:, None, :]
        w = np.stack([d[:, (m + 1) % 3, 0] * d[:, (m + 2) % 3, 1] - d[:, (m + 1) % 3, 1] * d[:, (m + 2) % 3, 0] for m in range(3)])
        area = w.sum(axis=0)
        hit = (area != 0) & ((w >= 0).all(axis=0) | (w <= 0).all(axis=0))
        z = (w[:, hit] * t[which[hit], :, 2].T).sum(axis=0) / area[hit]
        k = np.clip(np.ceil((z - grid.low[2]) / grid.h - 0.5), 0, grid.n[2]).astype(int)
        # A rising line enters through triangles that face down.
        np.add.at(steps, (i[hit], j[hit], k), np.where(area[hit] > 0, -1, 1).astype(np.int16))
    return np.cumsum(steps, axis=2)[:, :, :-1] > 0


def _spread(labels: np.ndarray, gas: np.ndarray) -> None:
    """Give every gas cell the label it can be reached from in the fewest steps."""
    flat, free = labels.reshape(-1), gas.reshape(-1)
    ny, nz = labels.shape[1], labels.shape[2]
    front = np.flatnonzero(flat)
    while len(front):
        found = []
        for step in (1, -1, nz, -nz, ny * nz, -ny * nz):
            # The box has an empty margin, so a step never leaves it from a gas cell.
            to = front + step
            ok = free[to] & (flat[to] == 0)
            to, source = to[ok], front[ok]
            flat[to] = flat[source]
            found.append(np.unique(to))
        front = np.concatenate(found)


def _pairs(a: np.ndarray, b: np.ndarray) -> set[tuple[int, int]]:
    """Every (a, b) found in neighboring cells, where neither is 0."""
    found = set()
    for axis in range(3):
        one, two = [slice(None)] * 3, [slice(None)] * 3
        one[axis], two[axis] = slice(1, None), slice(None, -1)
        for i, j in ((tuple(one), tuple(two)), (tuple(two), tuple(one))):
            hit = (a[i] > 0) & (b[j] > 0)
            if hit.any():
                found |= {divmod(int(v), 1 << 20) for v in np.unique((a[i][hit].astype(np.int64) << 20) + b[j][hit])}
    return found


def _cut_area(grid: Grid, cells: np.ndarray, normals: np.ndarray) -> float:
    """Area of a surface made of cell faces, given the cell behind each face and the face's direction.

    The directions add up to the flat area across each patch, so the staircase doesn't count.
    """
    if not len(cells):
        return 0.0
    ijk = np.stack(np.unravel_index(cells, tuple(grid.n)), axis=1)
    sector = np.floor((np.arctan2(grid.y[ijk[:, 1]], grid.x[ijk[:, 0]]) / (2 * np.pi) + 0.5) * SECTORS).astype(int) % SECTORS
    pairs = cKDTree(ijk).query_pairs(1.8, output_type="ndarray")
    pairs = pairs[sector[pairs[:, 0]] == sector[pairs[:, 1]]]
    link = sparse.coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(ijk), len(ijk)))
    count, patch = sparse.csgraph.connected_components(link, directed=False)
    total = np.stack([np.bincount(patch, normals[:, a], count) for a in range(3)], axis=1)
    return float(np.linalg.norm(total, axis=1).sum() * grid.h**2)


def _opening(grid: Grid, source: np.ndarray, through: np.ndarray, beyond: np.ndarray, depth: float) -> float:
    """The smallest cut between `source` and `beyond` in the first `depth` mm of `through`. All three are flat masks."""
    ny, nz = int(grid.n[1]), int(grid.n[2])
    steps = [(sign * stride, sign * np.eye(3)[axis]) for axis, stride in enumerate((ny * nz, nz, 1)) for sign in (1, -1)]
    left = through.copy()
    # Only cells of the source that touch the passage or what lies past it matter.
    front = np.flatnonzero(source)
    inner = (front >= ny * nz) & (front < source.size - ny * nz)
    front = front[inner]
    best, fixed = np.inf, []
    first = True
    for _ in range(int(depth / grid.h) + 1):
        cells, normals, following = [], [], []
        for stride, normal in steps:
            to = front + stride
            ok = (to >= 0) & (to < left.size)
            here, to = front[ok], to[ok]
            on = left[to]
            cells.append(here[on])
            normals.append(np.tile(normal, (int(on.sum()), 1)))
            following.append(to[on])
            if not first or not through.any():
                past = beyond[to]
                fixed.append((here[past], np.tile(normal, (int(past.sum()), 1))))
        every = np.concatenate([*cells, *(c for c, _ in fixed)])
        best = min(best, _cut_area(grid, every, np.concatenate([*normals, *(n for _, n in fixed)])))
        front = np.unique(np.concatenate(following))
        left[front] = False
        first = False
        if not len(front):
            break
    return round(best, 1)


def _plane(profile: Profile, spot: dict) -> float:
    """The middle of a bore's tightest stretch, where metal surrounds it."""
    k0, k1, k = (int(round((spot[e] - profile.z0) / profile.dz)) for e in ("from_mm", "to_mm", "z_mm"))
    inside = np.flatnonzero(profile.r[k0:k1 + 1] > spot["radius"] + 0.05) + k0
    before, after = inside[inside < k], inside[inside > k]
    low = before[-1] + 1 if len(before) else k0
    high = after[0] - 1 if len(after) else k1
    return profile.z((low + high) / 2)


def segment(mesh: Mesh, profile: Profile, start_z: float, bores: list[dict], plugs: list[tuple[float, float]],
            cell: float = CELL_MM) -> tuple[list[dict], list[dict]]:
    """Chambers from the muzzle to the front cap (BC, then one behind each further bore), and the side passages between them.

    `bores` are the tight spots from the first baffle to the front cap. `plugs` are (front z, radius) cylinders that the
    barrel fills behind the muzzle.
    """
    if not bores:
        return [], []
    grid = Grid(mesh, cell)
    filled = fill(mesh, grid)
    for z, radius in plugs:
        filled[grid.r < radius, : grid.k(z) + 1] = True
    closed = np.stack([ndimage.binary_fill_holes(filled[:, :, k]) for k in range(filled.shape[2])], axis=2)
    gas = closed & ~filled
    planes = [_plane(profile, b) for b in bores]
    for z, bore in zip(planes, bores):
        gas[grid.r < bore["radius"] + 0.75 * grid.h, grid.k(z)] = False

    labels = np.zeros(gas.shape, dtype=np.int16)
    middle = np.unravel_index(np.argmin(grid.r), grid.r.shape)
    edges = [start_z, *planes]
    outside = len(planes) + 1
    for n, (a, b) in enumerate(zip(edges, edges[1:]), 1):
        labels[middle[0], middle[1], grid.k(a) + 1: grid.k(b)] = n
    labels[middle[0], middle[1], grid.k(planes[-1]) + 1:] = outside
    labels[~gas] = 0

    # The chambers proper are what a ball as wide as the passage gap can reach from the axis.
    ball = PASSAGE_GAP_MM / 2
    open_air = np.where(closed | filled, 0, outside)
    wall = ndimage.distance_transform_edt(gas | (open_air > 0)) * grid.h
    parts, _ = ndimage.label((gas & (wall > ball)) | (labels > 0))
    reached = np.isin(parts, np.unique(parts[labels > 0]))
    roomy = gas & (ndimage.distance_transform_edt(~reached) * grid.h <= ball + grid.h / 2)
    _spread(labels, roomy)
    rest, count = ndimage.label(gas & (labels == 0))
    links = {n: set() for n in range(1, count + 1)}
    for part, label in _pairs(rest, labels) | _pairs(rest, open_air):
        links[part].add(label)
    # Corners the ball can't enter touch one chamber only, and go back to it.
    give = np.zeros(count + 1, dtype=np.int16)
    for part, found in links.items():
        give[part] = next(iter(found)) if len(found) == 1 else 0
    direct = {tuple(sorted(p)) for p in _pairs(labels, labels) | _pairs(labels, open_air) if p[0] != p[1]}
    labels += give[rest]
    cells = np.bincount(rest.ravel(), minlength=count + 1)

    def name(n: int) -> str:
        return "outside" if n == outside else "BC" if n == 1 else f"B{n - 1}"

    def reach(mask: np.ndarray) -> tuple[float | None, float | None]:
        used = np.flatnonzero(mask.any(axis=(0, 1)))
        if not len(used):
            return None, None
        return round(float(grid.z[used[0]] - grid.h / 2), 2), round(float(grid.z[used[-1]] + grid.h / 2), 2)

    open_to = {n: set() for n in range(1, outside + 1)}
    for a, b in direct:
        open_to[a].add(b)
        open_to[b].add(a)
    where = np.where(open_air > 0, outside, labels).reshape(-1)
    parts_flat, nothing = rest.reshape(-1), np.zeros(where.size, dtype=bool)

    def openings(n: int) -> list[dict]:
        return [{"to": name(m), "area_mm2": _opening(grid, where == n, nothing, where == m, 0)} for m in sorted(open_to[n])]

    passages = []
    for part, found in links.items():
        if len(found) > 1:
            low, high = reach(rest == part)
            passages.append({"connects": [name(n) for n in sorted(found)], "volume_mm3": round(int(cells[part]) * grid.h**3, 1),
                             "openings": [{"to": name(n), "area_mm2": _opening(
                                 grid, where == n, parts_flat == part, (where > 0) & (where != n), OPENING_DEPTH_MM)}
                                 for n in sorted(found)],
                             "gas_from_mm": low, "gas_to_mm": high})
    passages.sort(key=lambda p: (-p["volume_mm3"], p["gas_from_mm"]))

    chambers = []
    for n, bore in enumerate(bores, 1):
        inside = labels == n
        low, high = reach(inside)
        entry = {
            "id": name(n), "z_from_mm": round(float(edges[n - 1]), 2), "z_to_mm": round(float(edges[n]), 2),
            "volume_mm3": round(int(inside.sum()) * grid.h**3, 1), "bore_mm": round(2 * bore["radius"], 3),
            "gas_from_mm": low, "gas_to_mm": high, "probe_mm": None, "open_to": [name(m) for m in sorted(open_to[n])],
            "openings": openings(n),
        }
        # The roomiest spot the bullet doesn't sweep.
        i, j, k = np.nonzero(inside & (grid.r[:, :, None] > bore["radius"] + 1))
        level = (grid.z[k] > edges[n - 1]) & (grid.z[k] < edges[n])
        i, j, k = i[level], j[level], k[level]
        if len(i):
            best = int(np.argmax(np.minimum(wall[i, j, k], grid.r[i, j] - bore["radius"])))
            entry["probe_mm"] = [round(float(v), 2) for v in (grid.x[i[best]], grid.y[j[best]], grid.z[k[best]])]
        chambers.append(entry)
    return chambers, passages
