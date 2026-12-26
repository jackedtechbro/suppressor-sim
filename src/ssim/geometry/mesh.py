"""Work on an arbitrary STL or STEP file: read, repair, find units, bore axis and mount end, and measure the bore."""

import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import manifold3d as m3
import numpy as np
import trimesh

UNITS = {"mm": 1.0, "in": 25.4, "cm": 10.0, "m": 1000.0}


class GeometryError(ValueError):
    """The file can't be used as it is. The message says what to do."""


@dataclass
class Mesh:
    vertices: np.ndarray
    faces: np.ndarray
    notes: list[str] = field(default_factory=list)
    units: str | None = None  # what the file states, with the vertices already in mm; an STL states nothing
    solids: int | None = None

    @property
    def triangles(self) -> np.ndarray:
        return self.vertices[self.faces]

    @property
    def size(self) -> np.ndarray:
        return np.ptp(self.vertices, axis=0)

    @property
    def volume(self) -> float:
        t = self.triangles
        return float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6)

    def moved(self, rotation: np.ndarray, shift=(0, 0, 0), scale: float = 1.0) -> "Mesh":
        return Mesh((self.vertices * scale) @ rotation.T + np.asarray(shift), self.faces, self.notes)


def read_stl(path: Path) -> Mesh:
    if Path(path).suffix.lower() != ".stl":
        raise GeometryError(f"{Path(path).name}: only STL and STEP files are supported")
    try:
        loaded = trimesh.load(path, process=False, force="mesh")
        triangles = np.asarray(loaded.triangles, dtype=float)
    except FileNotFoundError:
        raise
    except Exception as error:
        raise GeometryError(f"{Path(path).name}: can't read it as an STL ({error})") from error
    triangles = triangles[np.isfinite(triangles).all(axis=(1, 2))]
    if len(triangles) < 4:
        raise GeometryError(f"{Path(path).name}: no triangles in it")
    return Mesh(triangles.reshape(-1, 3), np.arange(3 * len(triangles)).reshape(-1, 3))


def read_part(path: Path, units: str | None = None) -> Mesh:
    """`units` replaces what a STEP file states. For an STL, the caller scales."""
    if Path(path).suffix.lower() in (".step", ".stp"):
        from ssim.geometry.step import read_step
        return read_step(path, units)
    if Path(path).suffix.lower() in (".png", ".jpg", ".jpeg", ".svg"):
        raise GeometryError(f"{Path(path).name}: a drawing needs `ssim geometry section` first, which turns it into an STL")
    return read_stl(path)


# --- repair -----------------------------------------------------------------------------------------------------------

def edge_faults(faces: np.ndarray) -> tuple[int, int]:
    """(open, flipped) edges. Sound edges are used equally often in each direction."""
    edges = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    up = edges[:, 0] < edges[:, 1]
    _, index = np.unique(np.sort(edges, axis=1), axis=0, return_inverse=True)
    index = index.ravel()
    forward, backward = np.bincount(index, up), np.bincount(index, ~up)
    odd = (forward + backward) % 2 == 1
    return int(odd.sum()), int((~odd & (forward != backward)).sum())


def _weld(mesh: Mesh, tolerance: float) -> Mesh:
    _, first, index = np.unique(np.round(mesh.vertices / tolerance), axis=0, return_index=True, return_inverse=True)
    faces = index.ravel()[mesh.faces]
    a, b, c = faces.T
    faces = faces[(a != b) & (b != c) & (a != c)]
    turned = np.take_along_axis(faces, (np.argmin(faces, axis=1)[:, None] + np.arange(3)) % 3, axis=1)
    _, keep = np.unique(turned, axis=0, return_index=True)
    return Mesh(mesh.vertices[first], faces[np.sort(keep)], mesh.notes)


def _fill_holes(mesh: Mesh) -> tuple[Mesh, list[dict]]:
    counts = Counter()
    for a, b in np.concatenate([mesh.faces[:, [0, 1]], mesh.faces[:, [1, 2]], mesh.faces[:, [2, 0]]]).tolist():
        counts[a, b] += 1
    after = {}
    for (a, b), n in counts.items():
        for _ in range(n - counts.get((b, a), 0)):
            after.setdefault(b, []).append(a)
    vertices, faces, holes = list(mesh.vertices), list(mesh.faces), []
    while after:
        start = at = next(iter(after))
        loop = []
        while at in after:
            loop.append(at)
            following = after[at].pop()
            if not after[at]:
                del after[at]
            at = following
            if at == start:
                break
        if at != start or len(loop) < 3:
            raise GeometryError("the mesh has gaps that don't form closed holes, so it can't be repaired here")
        ring = mesh.vertices[loop]
        middle = len(vertices)
        vertices.append(ring.mean(axis=0))
        faces += [[loop[i], loop[(i + 1) % len(loop)], middle] for i in range(len(loop))]
        holes.append({"center": ring.mean(axis=0), "size": float(np.ptp(ring, axis=0).max())})
    return Mesh(np.array(vertices), np.array(faces), mesh.notes), holes


def repair(mesh: Mesh) -> Mesh:
    """Weld, close and orient the mesh. Raises when it can't be made watertight."""
    size, notes = float(mesh.size.max()), []
    best = None
    for tolerance in (1e-7, 1e-6, 1e-5, 1e-4):
        welded = _weld(mesh, tolerance * size)
        faults = edge_faults(welded.faces)
        if best is None or sum(faults) < sum(best[1]):
            best = welded, faults, tolerance
        if sum(faults) == 0:
            break
    out, faults, tolerance = best
    if tolerance > 1e-6:
        notes.append(f"joined corners up to {tolerance * size:.2g} units apart")
    if faults[0] or faults[1]:
        before = faults
        fixed = trimesh.Trimesh(out.vertices, out.faces, process=False)
        trimesh.repair.fix_winding(fixed)
        turned = Mesh(np.asarray(fixed.vertices), np.asarray(fixed.faces))
        if sum(edge_faults(turned.faces)) < sum(faults):
            out = turned
            notes.append("turned inward-facing triangles around")
        if edge_faults(out.faces)[0]:
            out, holes = _fill_holes(out)
            for hole in holes:
                notes.append(f"closed a hole {hole['size']:.3g} units wide")
        faults = edge_faults(out.faces)
        if sum(faults):
            raise GeometryError(f"not watertight: {before[0]} open and {before[1]} flipped edges, and the repair failed. "
                                "Fix it in the CAD program or a mesh tool")
    out, turned = _orient_shells(out)
    if turned:
        notes.append(f"turned {turned} inside-out shell{'s' if turned > 1 else ''} around")
    out.notes = mesh.notes + notes
    return out


def _shells(mesh: Mesh) -> list[np.ndarray]:
    labels = trimesh.graph.connected_component_labels(
        np.concatenate([mesh.faces[:, [0, 1]], mesh.faces[:, [1, 2]]]), node_count=len(mesh.vertices))[mesh.faces[:, 0]]
    order = np.argsort(labels, kind="stable")
    return np.split(order, np.flatnonzero(np.diff(labels[order])) + 1)


def _orient_shells(mesh: Mesh) -> tuple[Mesh, int]:
    """A shell that isn't inside another one must face outward. Shells inside others may be cavities, so they stay."""
    faces, turned = mesh.faces.copy(), 0
    info = []
    for shell in _shells(mesh):
        part = Mesh(mesh.vertices, mesh.faces[shell])
        corners = part.triangles.reshape(-1, 3)
        info.append((shell, part.volume, corners.min(axis=0), corners.max(axis=0)))
    for i, (shell, volume, low, high) in enumerate(info):
        inside = any(j != i and (lo < low).all() and (hi > high).all() for j, (_, _, lo, hi) in enumerate(info))
        if volume < 0 and not inside:
            faces[shell] = faces[shell][:, ::-1]
            turned += 1
    return Mesh(mesh.vertices, faces, mesh.notes), turned


# --- booleans ---------------------------------------------------------------------------------------------------------

def to_solid(mesh: Mesh) -> m3.Manifold | None:
    """None when the mesh is closed but not a clean solid, e.g. where bodies touch along an edge."""
    shells = _shells(mesh)
    parts = []
    for shell in shells:
        used, index = np.unique(mesh.faces[shell], return_inverse=True)
        try:
            raw = m3.Mesh64(vert_properties=mesh.vertices[used].astype(np.float64),
                            tri_verts=index.reshape(-1, 3).astype(np.uint64))
            solid = m3.Manifold(raw)
        except Exception:
            return None
        if solid.status() != m3.Error.NoError or solid.is_empty():
            return None
        parts.append((solid, Mesh(mesh.vertices, mesh.faces[shell]).volume))
    bodies = sorted((p for p in parts if p[1] > 0), key=lambda p: p[1])
    if any(v < 0 for _, v in parts):
        # Shells that face inward are cavities, and manifold3d takes a body and its cavities as one mesh.
        if len(bodies) > 1:
            return None
        whole = m3.Manifold(m3.Mesh64(vert_properties=mesh.vertices.astype(np.float64), tri_verts=mesh.faces.astype(np.uint64)))
        return whole if whole.status() == m3.Error.NoError else None
    return m3.Manifold.batch_boolean([b for b, _ in bodies], m3.OpType.Add)


def outer_pieces(mesh: Mesh) -> int:
    """Bodies that don't touch each other. Overlapping bodies count as one."""
    if len(_shells(mesh)) == 1:
        return 1
    outward = [s for s in _shells(mesh) if Mesh(mesh.vertices, mesh.faces[s]).volume > 0]
    solid = to_solid(Mesh(mesh.vertices, mesh.faces[np.concatenate(outward)]))
    return len(solid.decompose()) if solid is not None else 1


def from_solid(solid: m3.Manifold) -> Mesh:
    raw = solid.to_mesh64()
    return Mesh(np.asarray(raw.vert_properties)[:, :3].astype(float), np.asarray(raw.tri_verts).astype(np.int64))


def read_solid(path: Path, units: str | None = None) -> m3.Manifold:
    """In mm. An STL without `units` is taken as mm, and a STEP file as what it states."""
    part = read_part(path, units)
    scale = UNITS[units or "mm"] if part.units is None else 1.0
    mesh = repair(part)
    solid = to_solid(Mesh(mesh.vertices * scale, mesh.faces))
    if solid is None:
        raise GeometryError(f"{Path(path).name}: not a clean solid")
    return solid


def write_stl(mesh: Mesh, path: Path) -> Mesh:
    """Binary STL. Returns the mesh as written, in 32-bit floats."""
    triangles = mesh.triangles.astype(np.float32)
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    record = np.zeros(len(triangles), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    record["n"], record["v"] = normals / np.where(lengths > 0, lengths, 1), triangles
    path.write_bytes(b"ssim".ljust(80, b" ") + np.uint32(len(triangles)).tobytes() + record.tobytes())
    return Mesh(mesh.vertices.astype(np.float32).astype(float), mesh.faces)


def mesh_check(mesh: Mesh) -> dict:
    edges = np.sort(np.concatenate([mesh.faces[:, [0, 1]], mesh.faces[:, [1, 2]], mesh.faces[:, [2, 0]]]), axis=1)
    counts = np.unique(edges, axis=0, return_counts=True)[1]
    return {
        "triangles": len(mesh.faces), "open_edges": edge_faults(mesh.faces)[0], "nonmanifold_edges": int((counts > 2).sum()),
        "signed_volume_mm3": round(mesh.volume, 1),
        "bbox_mm": [np.round(mesh.vertices.min(axis=0), 3).tolist(), np.round(mesh.vertices.max(axis=0), 3).tolist()],
    }


# --- bore axis --------------------------------------------------------------------------------------------------------

def _segment_distance(a: np.ndarray, b: np.ndarray, point=(0.0, 0.0)) -> np.ndarray:
    """Distance from a 2D point to each segment."""
    a, d = a - point, b - a
    length = np.einsum("ij,ij->i", d, d)
    t = np.clip(-np.einsum("ij,ij->i", a, d) / np.where(length > 0, length, 1), 0, 1)
    return np.linalg.norm(a + t[:, None] * d, axis=1)


def frame(direction: np.ndarray) -> np.ndarray:
    """Rotation that turns `direction` into +Z. A direction along a file axis gives a clean 90 degree turn."""
    w = np.asarray(direction, dtype=float) / np.linalg.norm(direction)
    if w[2] > 1 - 1e-12:
        return np.eye(3)
    if w[2] < -1 + 1e-12:
        return np.diag([1.0, -1.0, -1.0])
    u = np.eye(3)[np.argmin(np.abs(w))]
    u = u - (u @ w) * w
    u /= np.linalg.norm(u)
    return np.array([u, np.cross(w, u), w])


def _clearance(flat: np.ndarray, point) -> float:
    """Radius of the see-through circle around a point, looking down the axis; 0 if something blocks it."""
    p = flat - np.asarray(point)
    cross = [p[:, i, 0] * p[:, (i + 1) % 3, 1] - p[:, i, 1] * p[:, (i + 1) % 3, 0] for i in range(3)]
    low, high = np.minimum.reduce(cross), np.maximum.reduce(cross)
    if ((low > 0) | (high < 0)).any():
        return 0.0
    return float(min(_segment_distance(p[:, i], p[:, (i + 1) % 3]).min() for i in range(3)))


def _best_circle(flat: np.ndarray, start, step: float) -> tuple[np.ndarray, float]:
    at, radius = np.asarray(start, dtype=float), _clearance(flat, start)
    low, high, reach = flat.min(axis=1), flat.max(axis=1), 2 * step

    def nearby():
        # Whatever limits or blocks a circle centred within `reach` of here lies inside this distance.
        gap = np.linalg.norm(np.maximum(0, np.maximum(low - at, at - high)), axis=1)
        return at, flat[gap <= radius + 2 * reach]

    anchor, near = nearby()
    while step > 1e-4:
        if np.linalg.norm(at - anchor) + step > reach:
            anchor, near = nearby()
        moves = [(at + step * np.array([math.cos(a), math.sin(a)])) for a in np.arange(8) * math.pi / 4]
        found = [(_clearance(near, p) if len(near) else 0.0, p) for p in moves]
        r, p = max(found, key=lambda x: x[0])
        if r > radius + 1e-7:
            at, radius = p, r
        else:
            step /= 2
    return at, radius


def _axis_of_revolution(mesh: Mesh) -> tuple[np.ndarray, np.ndarray]:
    """Direction and a point of the line that most surface normals pass through."""
    t = mesh.triangles
    normals = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    area = np.linalg.norm(normals, axis=1)
    good = area > 0
    normals, area = normals[good] / area[good, None], area[good]
    middle = mesh.vertices.mean(axis=0)
    scale = mesh.size.max()
    points = (t[good].mean(axis=1) - middle) / scale
    rows = np.hstack([np.cross(points, normals), normals])
    weight = area.copy()
    for _ in range(30):
        a = (rows * weight[:, None]).T @ rows
        # Eliminate the moment, then the direction is the smallest eigenvector of what is left.
        lower = np.linalg.pinv(a[3:, 3:])
        d = np.linalg.eigh(a[:3, :3] - a[:3, 3:] @ lower @ a[3:, :3])[1][:, 0]
        moment = -lower @ a[3:, :3] @ d
        residual = np.abs(rows @ np.concatenate([d, moment]))
        weight = area / (1 + (residual / 0.01) ** 2)
    # rows . (d, m) = n . (m + d x p), which vanishes for normals through the line when m = -(d x p0).
    return d, middle + scale * np.cross(d, moment) * -1


@dataclass
class Axis:
    direction: np.ndarray
    point: np.ndarray
    radius: float
    sure: bool = True


def find_axis(mesh: Mesh, direction=None) -> Axis:
    """The bore: the widest straight line of sight through the long way of the part."""
    if direction is not None:
        candidates = [(np.asarray(direction, dtype=float), None)]
    else:
        d, p = _axis_of_revolution(mesh)
        near = np.eye(3)[np.argmax(np.abs(d))]
        candidates = [(near * np.sign(d @ near), p)] if abs(d @ near) > math.cos(math.radians(0.1)) else [(d, p)]
        candidates += [(axis, None) for axis in np.eye(3)]
    found = []
    for d, p in candidates:
        rotation = frame(d)
        turned = mesh.vertices @ rotation.T
        flat = turned[mesh.faces][:, :, :2]
        low, high = turned.min(axis=0), turned.max(axis=0)
        starts = [(low[:2] + high[:2]) / 2] if p is None else [(rotation @ p)[:2], (low[:2] + high[:2]) / 2]
        step = float((high - low)[:2].min()) / 40
        for start in starts:
            at, radius = _best_circle(flat, start, step)
            if radius <= 0:
                grid = np.stack(np.meshgrid(*[np.linspace(low[k], high[k], 25)[1:-1] for k in (0, 1)]), -1).reshape(-1, 2)
                radii = [_clearance(flat, g) for g in grid]
                blocked = [(r, g) for r, g in zip(radii, grid) if 0 < r and _enclosed(flat, g)]
                if blocked:
                    at, radius = _best_circle(flat, max(blocked, key=lambda x: x[0])[1], step / 4)
            if radius > 0.005 * mesh.size.max() and _enclosed(flat, at):
                found.append((radius * (high - low)[2], Axis(rotation[2], rotation.T @ np.append(at, 0.0), radius)))
                break
        if found and p is not None and found[-1][1].radius * 2 > 0.03 * mesh.size.max():
            break
    if not found:
        raise GeometryError("no straight bore through the part. Check that it is a whole suppressor with an open bore, "
                            "or give the bore direction with --axis")
    return max(found, key=lambda f: f[0])[1]


def _enclosed(flat: np.ndarray, point) -> bool:
    """Is there material all around the point, seen down the axis?"""
    p = flat.reshape(-1, 2) - np.asarray(point)
    angles = np.sort(np.arctan2(p[:, 1], p[:, 0]))
    gaps = np.diff(np.append(angles, angles[0] + 2 * math.pi))
    return bool(gaps.max() < math.pi / 2)


def find_units(length: float, bore: float, width: float) -> tuple[str, bool]:
    """Units that make it a believable can, and whether only one does. Arguments are in file units."""
    def misfit(scale: float) -> float:
        total = 0.0
        for value, low, high in ((length * scale, 80, 320), (2 * bore * scale, 5.6, 14), (width * scale, 22, 65)):
            total += max(0.0, math.log(low / value), math.log(value / high))
        return total
    ranked = sorted((misfit(s), name) for name, s in UNITS.items())
    return ranked[0][1], ranked[0][0] < 0.25 and ranked[1][0] - ranked[0][0] > 0.4


# --- bore profile -----------------------------------------------------------------------------------------------------

@dataclass
class Profile:
    """Radius of the clear circle around the axis, in steps of `dz` from `z0`. Infinite where there is no part."""
    z0: float
    dz: float
    r: np.ndarray

    def at(self, z) -> np.ndarray:
        k = np.clip(np.round((np.asarray(z) - self.z0) / self.dz).astype(int), 0, len(self.r) - 1)
        return self.r[k]

    def z(self, k) -> float:
        return self.z0 + k * self.dz

    def first_below(self, radius: float, start: float | None = None, stop: float | None = None) -> float | None:
        z = self.z0 + self.dz * np.arange(len(self.r))
        hit = self.r < radius
        if start is not None:
            hit &= z >= start - self.dz / 2
        if stop is not None:
            hit &= z <= stop
        return float(z[np.argmax(hit)]) if hit.any() else None


def bore_profile(mesh: Mesh, dz: float = 0.05) -> Profile:
    t = mesh.triangles
    z0, z1 = t[:, :, 2].min(), t[:, :, 2].max()
    dz = max(dz, (z1 - z0) / 8000)
    n = int(round((z1 - z0) / dz)) + 1
    r = np.full(n, np.inf)

    def put(z, value):
        np.minimum.at(r, np.clip(np.round((z - z0) / dz).astype(int), 0, n - 1), value)

    for i in range(3):
        a, b = t[:, i], t[:, (i + 1) % 3]
        d = b - a
        length = np.einsum("ij,ij->i", d[:, :2], d[:, :2])
        s = np.clip(-np.einsum("ij,ij->i", a[:, :2], d[:, :2]) / np.where(length > 0, length, 1), 0, 1)
        nearest = a + s[:, None] * d
        put(nearest[:, 2], np.linalg.norm(nearest[:, :2], axis=1))
    flat = t[:, :, :2]
    cross = np.stack([flat[:, i, 0] * flat[:, (i + 1) % 3, 1] - flat[:, i, 1] * flat[:, (i + 1) % 3, 0] for i in range(3)])
    over = (cross > 0).all(axis=0) | (cross < 0).all(axis=0)
    if over.any():
        put(t[over][:, :, 2].mean(axis=1), 0.0)

    first = np.ceil((t[:, :, 2].min(axis=1) - z0) / dz).astype(int)
    last = np.floor((t[:, :, 2].max(axis=1) - z0) / dz).astype(int)
    counts = np.maximum(last - first + 1, 0)
    for chunk in np.array_split(np.arange(len(t)), max(1, int(counts.sum() // 2_000_000) + 1)):
        c = counts[chunk]
        which = np.repeat(chunk, c)
        k = np.repeat(first[chunk], c) + np.arange(c.sum()) - np.repeat(np.cumsum(c) - c, c)
        h = z0 + k * dz
        corner = t[which]
        ends, valid = [], []
        for i in range(3):
            a, b = corner[:, i], corner[:, (i + 1) % 3]
            crosses = (a[:, 2] < h) != (b[:, 2] < h)
            f = (h - a[:, 2]) / np.where(crosses, b[:, 2] - a[:, 2], 1)
            ends.append(a[:, :2] + f[:, None] * (b[:, :2] - a[:, :2]))
            valid.append(crosses)
        valid, ends = np.stack(valid), np.stack(ends)
        two = valid.sum(axis=0) == 2
        i0 = np.argmax(valid, axis=0)
        i1 = 2 - np.argmax(valid[::-1], axis=0)
        row = np.arange(len(h))
        np.minimum.at(r, k[two], _segment_distance(ends[i0, row][two], ends[i1, row][two]))
    return Profile(float(z0), dz, r)


def tight_spots(profile: Profile, start: float) -> list[dict]:
    """Each run of tight bore is one baffle, washer or cap; reports its smallest radius."""
    k0 = max(0, int(math.ceil((start - profile.z0) / profile.dz)))
    r = profile.r[k0:]
    if not np.isfinite(r).any():
        return []
    # A run ends where the bore opens to well past the tightest bore of the whole path.
    limit = r.min() + 1.6
    spots, current = [], None
    for k, value in enumerate(r, k0):
        if value <= limit:
            if current is None or profile.z(k) - current["to_mm"] > 1.5:
                current = {"z_mm": profile.z(k), "from_mm": profile.z(k), "to_mm": profile.z(k), "radius": float(value)}
                spots.append(current)
            current["to_mm"] = profile.z(k)
            if value < current["radius"] - 1e-3:
                current["radius"], current["z_mm"] = float(value), profile.z(k)
    return spots
