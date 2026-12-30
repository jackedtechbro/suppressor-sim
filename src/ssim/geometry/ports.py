"""Find a can's side ports, the narrow sleeves behind them and the holes that join those to the inside."""

import hashlib
import json
from pathlib import Path

import numpy as np
from scipy import ndimage

from ssim.geometry.chambers import Grid, fill
from ssim.geometry.mesh import Mesh, read_stl

CELL_MM = 0.35
# An opening can be this wide and still count as a way through the wall instead of the can's own shape.
OPENING_MM = 16.0
# A way through a wall no wider than this around the can is a port or a hole. The space it leads to isn't part of it.
HOLE_MM = 10.0
# Smaller leftovers are the edges of round holes and the noise of the sampling.
MIN_MM3 = 2.0
# A space open to the outside that is shallower than this is a groove or a recess in it.
RECESS_MM = 4.0
SLEEVE_MM3 = 50.0
# Only this much of a hole counts, from the sleeve or the outside. What follows is the chamber it opens into.
HOLE_DEPTH_MM, PORT_DEPTH_MM = 3.0, 8.0
# A longer slot along the can is a sleeve of its own.
LONG_MM = 25.0
END_MM = 2.0
# How much of the gas around an opening gets its cells too, but no more than this many of them.
MARGIN_MM, MARGIN_CELLS = 1.0, 4
# A wide port with this many cells across doesn't get finer ones.
PLENTY, PLENTY_IN_HOLES = 16, 8
# Separate boxes have to save this much of a ring around the axis, because every box also costs time of its own.
BOXES_SAVE = 0.6
SLEEVE_CELL_MM, SLEEVE_CELLS = 0.5, 3
# A new ring starts where one ring around everything so far would be this much larger than its parts.
SPAN_MM, SPAN_FULL = 2.0, 1.25
FOUND = "ports.json"
ALL_ROUND = np.ones((3, 3, 3), bool)


def _directions() -> np.ndarray:
    """One of each pair of opposite ways to look, about 15 degrees apart"""
    n = 180
    z = (np.arange(n) + 0.5) / n
    turn = np.pi * (3 - 5**0.5) * np.arange(n)
    return np.vstack([np.eye(3), np.stack([np.sqrt(1 - z**2) * np.cos(turn), np.sqrt(1 - z**2) * np.sin(turn), z], axis=1)])


def _between(solid: np.ndarray, cells: np.ndarray, h: float) -> np.ndarray:
    """Which cells have metal on two opposite sides. The others are only in the shade of the can's outside."""
    reach = int(OPENING_MM / h) + 1
    # With this much room around it, a step never leaves the box.
    solid = np.pad(solid, reach)
    flat, at = solid.reshape(-1), np.ravel_multi_index(tuple((cells + reach).T), solid.shape)
    left, found = np.arange(len(cells)), np.zeros(len(cells), bool)
    for way in sorted(((a, b, c) for a in (0, 1, -1) for b in (0, 1, -1) for c in (0, 1, -1) if (a, b, c) > (0, 0, 0)), key=np.count_nonzero):
        step, most = int(np.dot(way, np.array(solid.strides) // solid.itemsize)), int(OPENING_MM / h / np.linalg.norm(way))
        total, on = np.zeros(len(cells), int), left
        for sign in (1, -1):
            hit, going = [], on
            for n in range(1, most + 1):
                metal = flat[at[going] + sign * n * step]
                total[going[metal]] += n
                hit.append(going[metal])
                going = going[~metal]
            on = np.concatenate(hit)
        found[on[total[on] <= most]] = True
        left = left[~found[left]]
    return found


def _narrow_around(solid: np.ndarray, grid: Grid, cells: np.ndarray) -> np.ndarray:
    """Which cells have metal on both sides within HOLE_MM, going around the axis"""
    x, y = grid.x[cells[:, 0]], grid.y[cells[:, 1]]
    r = np.maximum(np.hypot(x, y), grid.h)
    sides, all_cells = [], np.arange(len(cells))
    for sign in (1, -1):
        far, going = np.full(len(cells), np.inf), all_cells
        for step in np.arange(1, HOLE_MM / grid.h + 1) * grid.h:
            # Past half a turn it would meet the far side of the can.
            going = going[step < np.pi * r[going]]
            c, s = np.cos(step / r[going]), sign * np.sin(step / r[going])
            i = np.clip(((x[going] * c - y[going] * s - grid.low[0]) / grid.h).astype(int), 0, grid.n[0] - 1)
            j = np.clip(((x[going] * s + y[going] * c - grid.low[1]) / grid.h).astype(int), 0, grid.n[1] - 1)
            hit = solid[i, j, cells[going, 2]]
            far[going[hit]] = step
            going = going[~hit]
        sides.append(far)
    return sides[0] + sides[1] <= HOLE_MM + grid.h


def _across(triangles: np.ndarray, at: np.ndarray) -> float:
    """The least distance between metal on two opposite sides of a point, mm"""
    low, high = triangles.min(axis=1), triangles.max(axis=1)
    near = triangles[((low < at + OPENING_MM) & (high > at - OPENING_MM)).all(axis=1)] - at
    if not len(near):
        return np.inf
    a, e1, e2 = near[:, 0], near[:, 1] - near[:, 0], near[:, 2] - near[:, 0]
    best = np.inf
    for way in _directions():
        p = np.cross(way, e2)
        det = (e1 * p).sum(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            u = -(a * p).sum(axis=1) / det
            q = np.cross(-a, e1)
            v = (q @ way) / det
            t = (e2 * q).sum(axis=1) / det
            t = t[(np.abs(det) > 1e-12) & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9)]
        ahead, behind = t[t > 0], -t[t < 0]
        if len(ahead) and len(behind):
            best = min(best, ahead.min() + behind.min())
    return float(best)


def _tightest(room: np.ndarray, cells: np.ndarray, along: np.ndarray, h: float) -> np.ndarray:
    """The middle of a passage where it is tightest, going along it. `room` is every cell's distance to metal."""
    step = np.floor((along - along.min()) / (2 * h)).astype(int)
    size = np.bincount(step)
    # The slanted ends of a passage are slivers, which say nothing about its width.
    whole = np.flatnonzero(size >= 0.5 * np.median(size[size > 0]))
    wide = room[tuple(cells.T)]
    middles = [np.flatnonzero(step == s)[np.argmax(wide[step == s])] for s in whole]
    return cells[min(middles, key=lambda m: wide[m])]


def _parts(mask: np.ndarray, structure=None) -> list[np.ndarray]:
    """The cells of each connected part"""
    labels, _ = ndimage.label(mask, structure)
    return [np.argwhere(labels[box] == n) + [s.start for s in box] for n, box in enumerate(ndimage.find_objects(labels), 1)]


def _touching(mask: np.ndarray, other: np.ndarray) -> np.ndarray:
    """The connected parts of `mask` that lie next to `other`"""
    labels, _ = ndimage.label(mask)
    beside = np.unique(labels[ndimage.binary_dilation(other)])
    return np.isin(labels, beside[beside > 0])


def _within_mm(mask: np.ndarray, distance: float, h: float) -> np.ndarray:
    return ndimage.distance_transform_edt(~mask) * h <= distance


def _spans(z: np.ndarray, r: np.ndarray, h: float) -> list[list[float]]:
    """[z0, z1, r0, r1] rings that follow the cells along the can, so a bent sleeve isn't one thick ring"""
    step = np.floor((z - z.min() + h / 2) / SPAN_MM).astype(int)
    bins = [[z[on].min() - h / 2, z[on].max() + h / 2, max(np.percentile(r[on], 0.5) - h / 2, 0), np.percentile(r[on], 99.5) + h / 2]
            for on in (step == s for s in np.unique(step))]
    size = lambda s: (s[1] - s[0]) * (s[3] ** 2 - s[2] ** 2)  # noqa: E731
    out = [bins[0]]
    filled = size(bins[0])
    for b in bins[1:]:
        both = [out[-1][0], b[1], min(out[-1][2], b[2]), max(out[-1][3], b[3])]
        if size(both) <= SPAN_FULL * (filled + size(b)):
            out[-1], filled = both, filled + size(b)
        else:
            out.append(b)
            filled = size(b)
    return [[round(float(v), 2) for v in s] for s in out]


def _group(kind: str, grid: Grid, parts: list[tuple[np.ndarray, np.ndarray]], room: np.ndarray, triangles: np.ndarray) -> dict:
    """`parts` are each passage's cells and its tightest one"""
    every, half = np.vstack([cells for cells, _ in parts]), grid.h / 2
    r, axes = grid.r[every[:, 0], every[:, 1]], (grid.x, grid.y, grid.z)
    # Measured on the mesh itself, where the cells say it is tightest.
    spots = sorted({tuple(spot) for _, spot in parts}, key=lambda spot: room[spot])[:3]
    width = min(_across(triangles, np.array([axis[i] for axis, i in zip(axes, spot)])) for spot in spots)
    boxes = [[round(float(v), 2) for v in (*(a[q.min()] - half for a, q in zip(axes, cells.T)), *(a[q.max()] + half for a, q in zip(axes, cells.T)))]
             for cells, _ in parts]
    # The odd cell at the end of a slanted port would stretch the whole group.
    low, high = np.percentile(r, [0.5, 99.5])
    return {"kind": kind, "count": len(parts), "width_mm": round(width, 2),
            "z_from_mm": round(float(grid.z[every[:, 2].min()] - half), 2), "z_to_mm": round(float(grid.z[every[:, 2].max()] + half), 2),
            "r_from_mm": round(float(max(low - half, 0)), 2), "r_to_mm": round(float(high + half), 2),
            "spans_mm": _spans(grid.z[every[:, 2]], r, grid.h), "boxes_mm": boxes}


def _side_by_side(parts: list[tuple[np.ndarray, np.ndarray]]) -> list[list[tuple[np.ndarray, np.ndarray]]]:
    """Ports beside each other around the can are one group"""
    groups, front = [], -1
    for part in sorted(parts, key=lambda p: p[0][:, 2].min()):
        if part[0][:, 2].min() > front:
            groups.append([])
        groups[-1].append(part)
        front = max(front, part[0][:, 2].max())
    return groups


def find(can: Mesh, muzzle_z: float, barrel_od: float, bore: float, cell: float = CELL_MM) -> list[dict]:
    """The groups of ports, holes and sleeves, from the rear to the front.

    `opening` leads through the can's outside, `sleeve` is a passage behind one, and `hole` joins a sleeve to the inside. Openings in the
    front face count too, but not the bore's own exit or a gap around the barrel. All in mm, +z toward the exit.
    """
    grid = Grid(can, cell)
    h = grid.h
    solid = fill(can, grid)
    solid[grid.r < barrel_od / 2, : grid.k(muzzle_z) + 1] = True

    # Outside is what a ball as wide as the widest opening can reach without going through one.
    pad = int(np.ceil(OPENING_MM / 2 / h)) + 4
    free, _ = ndimage.label(ndimage.distance_transform_edt(~np.pad(solid, pad)) * h > OPENING_MM / 2)
    within = ~_within_mm(free == free[0, 0, 0], OPENING_MM / 2, h)[pad:-pad, pad:-pad, pad:-pad] | solid
    del free
    gas = within & ~solid
    edge = np.argwhere(gas & (ndimage.distance_transform_edt(within) * h <= OPENING_MM / 2))
    shade = np.zeros(gas.shape, bool)
    shade[tuple(edge[~_between(solid, edge, h)].T)] = True
    # A wide chamber has no metal close by on two sides either, but it isn't open to the outside.
    gas &= ~_touching(shade, ~within)

    labels, _ = ndimage.label(gas)
    ahead = grid.k(muzzle_z) + 2
    axis = labels[grid.r < bore / 2][:, ahead:]
    axis = axis[axis > 0]
    if not len(axis):
        return []
    gas = labels == np.bincount(axis).argmax()

    cells = np.argwhere(gas)
    tight = np.zeros(gas.shape, bool)
    tight[tuple(cells[_narrow_around(solid, grid, cells)].T)] = True
    # Going around close to a round wall runs into its stair steps, which leaves a layer one cell thick.
    tight &= ndimage.binary_dilation(ndimage.binary_opening(tight), ALL_ROUND)
    # With the holes shut, what the axis still reaches is the inside, and the rest is sleeves.
    spaces, _ = ndimage.label(gas & ~tight)
    middle = spaces[grid.r < bore / 2][:, ahead:]
    inside = np.isin(spaces, np.unique(middle[middle > 0]))
    spaces[inside] = 0
    mouth = gas & ndimage.binary_dilation(~(gas | solid))
    size, open_size = (np.bincount(spaces[mask], minlength=spaces.max() + 1) for mask in (spaces > 0, mouth))
    recess = np.isin(spaces, np.flatnonzero((size > 0) & (size * h < RECESS_MM * open_size)))
    gas &= ~recess
    spaces[recess] = 0
    holes, _ = ndimage.label(tight & gas)

    mouths = np.zeros(gas.shape, bool)
    for part in _parts(gas & ndimage.binary_dilation(~(gas | solid)), ALL_ROUND):
        r, z = grid.r[part[:, 0], part[:, 1]], grid.z[part[:, 2]]
        around_barrel = z.min() < muzzle_z and r[z < muzzle_z].min() < barrel_od / 2 + 1.5 * h
        if r.min() >= bore / 2 and not around_barrel:
            mouths[tuple(part.T)] = True
    if not mouths.any():
        return []
    size, least = np.bincount(holes.ravel()), MIN_MM3 / h**3

    def beside(mask: np.ndarray, labels: np.ndarray) -> set[int]:
        return set(np.unique(labels[ndimage.binary_dilation(mask)]).tolist()) - {0}

    # From the outside in, through every sleeve that isn't the inside itself. A notch in an outer edge leads nowhere.
    leads = beside((spaces > 0) | inside, holes)
    open_holes = {n for n in beside(mouths, holes) if size[n] >= least} & leads
    ways, behind = set(open_holes), beside(mouths | np.isin(holes, list(open_holes)), spaces)
    while True:
        more = {n for n in beside(np.isin(spaces, list(behind)), holes) if size[n] >= least} - ways
        ways |= more
        further = beside(np.isin(holes, list(more)), spaces) - behind if more else set()
        if not further:
            break
        behind |= further
    sleeve = np.isin(spaces, list(behind))

    def near(labels: set[int], start: np.ndarray, depth: float) -> list[np.ndarray]:
        """The part of these holes that starts at `start`, no deeper than `depth`"""
        return [c for c in _parts(_touching(np.isin(holes, list(labels)) & _within_mm(start, depth, h), start)) if len(c) >= least]

    ports, joins = near(open_holes, mouths, PORT_DEPTH_MM), near(ways - open_holes, sleeve, HOLE_DEPTH_MM)
    long = [c for c in joins if np.ptp(c[:, 2]) * h > LONG_MM]
    joins = [c for c in joins if np.ptp(c[:, 2]) * h <= LONG_MM]
    # A gap all the way around has no sides to be narrow between, so its cells are those next to the outside.
    rings = [c for c in _parts(mouths & (holes == 0), ALL_ROUND) if len(c) >= least]

    room = ndimage.distance_transform_edt(~solid) * h
    triangles = can.triangles

    outside = ~(gas | solid)

    def through(cells: np.ndarray) -> np.ndarray:
        """How far each cell is along the port's own way out: toward the front, or straight out"""
        face = cells[mouths[tuple(cells.T)]]
        forward = outside[face[:, 0], face[:, 1], np.minimum(face[:, 2] + 1, grid.n[2] - 1)]
        return grid.z[cells[:, 2]] if len(face) and forward.mean() > 0.5 else grid.r[cells[:, 0], cells[:, 1]]

    def spot(cells: np.ndarray, along: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return cells, _tightest(room, cells, along, h)

    def along_can(cells: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """A sleeve's tightest place, away from the walls it ends at"""
        z = grid.z[cells[:, 2]]
        clear = (z > z.min() + END_MM) & (z < z.max() - END_MM)
        mid = cells[clear] if clear.any() else cells
        return cells, _tightest(room, mid, grid.z[mid[:, 2]], h)

    def next_to(ring: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The gas just behind a gap that goes all the way around"""
        reach = int(2 * MARGIN_MM / h) + 2
        low = np.maximum(ring.min(axis=0) - reach, 0)
        box = tuple(slice(a, b) for a, b in zip(low, ring.max(axis=0) + reach + 1))
        spots = np.ones(gas[box].shape, bool)
        spots[tuple((ring - low).T)] = False
        away = ndimage.distance_transform_edt(spots) * h
        cells = np.argwhere(gas[box] & (away <= 2 * MARGIN_MM))
        return spot(cells + low, away[tuple(cells.T)])

    groups = [("opening", g) for g in _side_by_side([spot(c, through(c)) for c in ports])]
    groups += [("opening", g) for g in _side_by_side([next_to(c) for c in rings])]
    groups += [("hole", g) for g in _side_by_side([spot(c, grid.r[c[:, 0], c[:, 1]]) for c in joins])]
    groups += [("sleeve", [along_can(c)]) for c in _parts(sleeve) if len(c) >= SLEEVE_MM3 / h**3]
    groups += [("sleeve", g) for g in _side_by_side([along_can(c) for c in long])]
    return sorted((_group(kind, grid, parts, room, triangles) for kind, parts in groups), key=lambda g: (g["z_from_mm"], g["kind"]))


def of_folder(folder: Path) -> list[dict]:
    """The same for a folder from `ssim geometry prep`, kept in it for next time. A bare muzzle has none."""
    can, kept = folder / "can.stl", folder / FOUND
    if not can.exists():
        return []
    sha = hashlib.sha256(can.read_bytes()).hexdigest()
    if kept.exists() and (told := json.loads(kept.read_text()))["can_sha256"] == sha:
        return told["groups"]
    g = json.loads((folder / "geometry.json").read_text())
    groups = find(read_stl(can), g["muzzle_z_mm"], g["barrel_od_mm"], g["bore_mm"])
    kept.write_text(json.dumps({"can_sha256": sha, "groups": groups}))
    return groups


def zones(groups: list[dict], port_mm: float) -> list[tuple[str, list[float], float]]:
    """(shape, its numbers, cell size) in mm around each group, for `port_mm` cells in the openings.

    A port wide enough to have 16 cells across with coarser ones gets those. The holes behind the ports get cells at least twice as large,
    up to 0.5 mm when that leaves 8 across, and the sleeves 0.5 mm unless that leaves fewer than 3.
    """
    out = []
    for g in groups:
        finest, widest = {"opening": (port_mm, 1), "hole": (2 * port_mm, SLEEVE_CELL_MM), "sleeve": (2 * port_mm, SLEEVE_CELL_MM)}[g["kind"]]
        cell, wanted = max(port_mm, min(finest, widest)), {"opening": PLENTY, "hole": PLENTY_IN_HOLES, "sleeve": SLEEVE_CELLS}[g["kind"]]
        while 2 * cell <= widest and g["width_mm"] >= wanted * 2 * cell:
            cell *= 2
        edge = min(MARGIN_MM, MARGIN_CELLS * cell)
        rings = [("cyl", [r1 + edge, z0 - edge, z1 + edge, max(r0 - edge, 0)], cell) for z0, z1, r0, r1 in g["spans_mm"]]
        boxes = [("box", [v - edge for v in b[:3]] + [v + edge for v in b[3:]], cell) for b in g["boxes_mm"]]
        # The solver fills whole blocks of 8 cells.
        block = 8 * cell
        ring = sum(np.pi * ((v[0] + block / 2) ** 2 - max(v[3] - block / 2, 0) ** 2) * (v[2] - v[1] + block) for _, v, _ in rings)
        apart = sum(np.prod([v[i + 3] - v[i] + block for i in range(3)]) for _, v, _ in boxes)
        out += boxes if apart < BOXES_SAVE * ring else rings
    return out
