"""Draw mid-plane slices: plot_slices.py <out.png> <field> <vmin> <vmax> <zmin> <zmax> <xmax> <slice files...> (m, SI)"""
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from slices import read_slice

out, field = sys.argv[1:3]
vmin, vmax, z0, z1, xm = map(float, sys.argv[3:8])
files = sys.argv[8:]
fig, axes = plt.subplots(len(files), 1, figsize=(11, 11 * 2 * xm / (z1 - z0) * len(files) + 0.5), squeeze=False)
for ax, f in zip(axes[:, 0], files):
    t, base, boxes = read_slice(f)
    for b in sorted(boxes, key=lambda b: b["lev"]):
        nk, ni = b["V"].shape
        ext = (b["z0"], b["z0"] + nk * b["dx"], b["x0"], b["x0"] + ni * b["dx"])
        if ext[1] < z0 or ext[0] > z1 or ext[3] < -xm or ext[2] > xm:
            continue
        q = b[field] / (1e5 if field == "p" else 1)
        im = ax.imshow(np.where(b["V"] > 0, q, np.nan).T, origin="lower", extent=ext, vmin=vmin, vmax=vmax,
                       cmap="turbo", interpolation="nearest", zorder=b["lev"])
        ax.add_patch(plt.Rectangle((ext[0], ext[2]), ext[1] - ext[0], ext[3] - ext[2], fc="0.5", zorder=b["lev"] - 0.5))
    ax.set(xlim=(z0, z1), ylim=(-xm, xm), title=f"{field}  t = {t * 1e3:.3f} ms", aspect="equal")
    fig.colorbar(im, ax=ax, shrink=0.8)
fig.tight_layout()
fig.savefig(out, dpi=75)
