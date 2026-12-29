"""Read the solver's mid-plane slice and 3D field files."""
from pathlib import Path

import numpy as np

# v, the swirl through the plane, needs wall friction: 9 values hold NaN there without it. Older files have 8 values, or 7 without v.
FIELDS = ("V", "p", "T", "rho", "u", "w", "Y", "v", "A")


def _columns(data):
    """7, 8 or 9 values per cell, whichever makes the boxes end exactly at the end of the file."""
    for nv in (9, 8, 7):
        off = 16
        while off + 20 <= len(data):
            _, i0, i1, k0, k1 = (int(v) for v in np.frombuffer(data, "<i4", 5, off))
            if i1 < i0 or k1 < k0:
                break
            off += 44 + 4 * nv * (i1 - i0 + 1) * (k1 - k0 + 1)
        if off == len(data):
            return nv
    raise ValueError("not a slice file")


def read_slice(path):
    data = Path(path).read_bytes()
    t, base = np.frombuffer(data, "<f8", 2)
    off, boxes, nv = 16, [], _columns(data)
    while off < len(data):
        lev, i0, i1, k0, k1 = np.frombuffer(data, "<i4", 5, off)
        xlo, zlo, dx = np.frombuffer(data, "<f8", 3, off + 20)
        off += 44
        ni, nk = i1 - i0 + 1, k1 - k0 + 1
        arr = np.frombuffer(data, "<f4", nv * ni * nk, off).reshape(nv, nk, ni)
        off += arr.size * 4
        boxes.append({"lev": lev, "i0": i0, "k0": k0, "x0": xlo + i0 * dx, "z0": zlo + k0 * dx,
                      "dx": dx, **dict(zip(FIELDS, arr))})
    return t, base, boxes


def axis_line(path, x=0.0):
    """Field values along z next to x, from a single-level run."""
    t, base, boxes = read_slice(path)
    rows = []
    for b in boxes:
        i = int(np.floor((x + 1e-9 - b["x0"]) / b["dx"]))
        if 0 <= i < b["V"].shape[1]:
            z = b["z0"] + (np.arange(b["V"].shape[0]) + 0.5) * b["dx"]
            rows.append(np.column_stack([z] + [b[f][:, i] for f in FIELDS if f in b]))
    a = np.vstack(rows)
    a = a[np.argsort(a[:, 0])]
    return t, base, dict(zip(("z",) + FIELDS, a.T))


def read_field(path):
    """Time, bullet base, first-cell corner, cell size and {u, v, w, p} arrays [z, y, x]; NaN is solid."""
    data = Path(path).read_bytes()
    t, base = np.frombuffer(data, "<f8", 2)
    nx, ny, nz = np.frombuffer(data, "<i4", 3, 16)
    x0, y0, z0, dx = np.frombuffer(data, "<f4", 4, 28)
    scale = np.frombuffer(data, "<f4", 4, 44)
    raw = np.frombuffer(data, "<i2", 4 * nx * ny * nz, 60).reshape(4, nz, ny, nx)
    vals = np.where(raw == -32768, np.nan, raw * scale[:, None, None, None])
    return t, base, (x0, y0, z0), dx, dict(zip(("u", "v", "w", "p"), vals))
