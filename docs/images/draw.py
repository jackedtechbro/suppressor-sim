"""Draws the README's pictures from finished runs.

    uv run --with matplotlib python docs/images/draw.py [name ...]

It needs ffmpeg and ImageMagick, reads runs/ (not in the repo) and writes beside itself. Every colour is the solver's own output on the cut through the bore.
Between cells it is smoothed, and the metal is drawn from the STL, so its edges are sharper than the solver's cells.
"""
import json
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import trimesh
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap, LogNorm, Normalize
from matplotlib.patches import PathPatch, Rectangle
from matplotlib.path import Path as Line
from scipy import ndimage

from ssim.results.plane import mach
from ssim.results.run import Run

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "solver/tools"))
from slices import read_slice  # noqa: E402

CANS = {"traditional": "traditional-r1", "flow-through": "advanced-v1-r1", "bare": "bare-r1"}
INK, SOFT, BACK, METAL, EDGE, BRASS = "#e9edf1", "#93a0ad", "#0c1015", "#3a444f", "#8593a1", "#d9a35b"
HEAT = LinearSegmentedColormap.from_list("heat", ["#0c1015", "#2b1a4a", "#7a1f5c", "#cf3f3a", "#f58b2c", "#ffd873", "#fffbe8"])
COLD = LinearSegmentedColormap.from_list("cold", ["#0c1015", "#10304e", "#17638c", "#25a5a8", "#8fdc9a", "#f6f7c1"])
GREY = LinearSegmentedColormap.from_list("grey", ["#0c1015", "#e9edf1"])
plt.rcParams.update({"font.family": ["Helvetica Neue", "Arial", "DejaVu Sans"], "text.color": INK, "axes.labelcolor": SOFT, "xtick.color": SOFT,
                     "ytick.color": SOFT, "figure.facecolor": BACK, "savefig.facecolor": BACK, "axes.facecolor": BACK, "axes.edgecolor": METAL, "font.size": 11})


@lru_cache
def run_of(name):
    return Run(ROOT / "runs" / CANS[name])


@lru_cache
def slices(name):
    """(ms after the bullet's base leaves the barrel, path)"""
    run = run_of(name)
    return [(read_slice(p)[0] * 1e3 - run.exit_time * 1e3, p) for p in sorted((ROOT / "runs" / CANS[name] / "out").glob("slice_*.bin"))]


def nearest(name, ms):
    return min(slices(name), key=lambda s: abs(s[0] - ms))


@lru_cache
def outlines(name):
    """Closed outlines of the barrel and the can on y = 0, in mm (z, x)"""
    out = []
    for part in ("barrel", "can"):
        path = ROOT / "runs" / CANS[name] / f"geometry/{part}.stl"
        if path.exists():
            cut = trimesh.load(path).section(plane_origin=[0, 1e-4, 0], plane_normal=[0, 1, 0])
            loops = [np.asarray(loop)[:, [2, 0]] for loop in cut.discrete]
            out.append(Line.make_compound_path(*(Line(loop, closed=True) for loop in loops)))
    return out


def grid(path, box, h, value, fill=True):
    """`value` of each cell on an even grid over box = (z0, z1, x0, x1) in mm. Solid cells take the nearest gas, or stay NaN without `fill`."""
    _, base, boxes = read_slice(path)
    nz, nx = round((box[1] - box[0]) / h), round((box[3] - box[2]) / h)
    z, x = box[0] + h * (np.arange(nz) + 0.5), box[2] + h * (np.arange(nx) + 0.5)
    out = np.full((nx, nz), np.nan)
    for b in sorted(boxes, key=lambda b: b["lev"]):
        d = b["dx"] * 1e3
        i, k = np.floor((x - b["x0"] * 1e3) / d).astype(int), np.floor((z - b["z0"] * 1e3) / d).astype(int)
        inside = np.ix_((i >= 0) & (i < b["V"].shape[1]), (k >= 0) & (k < b["V"].shape[0]))
        if inside[0].size and inside[1].size:
            found = np.where(b["V"] > 0.02, value(b), np.nan).T
            out[inside] = found[np.ix_(i[inside[0].ravel()], k[inside[1].ravel()])]
    if not fill:
        return out, base * 1e3
    empty = np.isnan(out)
    if empty.any():
        out = out[tuple(ndimage.distance_transform_edt(empty, return_distances=False, return_indices=True))]
    return ndimage.gaussian_filter(out, 0.45 / h), base * 1e3


def schlieren(box, h, path):
    rho, base = grid(path, box, h, lambda b: b["rho"])
    size = np.hypot(*np.gradient(rho, h)) / rho
    return 1 - np.exp(-size / 0.12), base


def field(name, path, box, h, what):
    if what == "schlieren":
        return schlieren(box, h, path)
    pick = {"temperature": lambda b: b["T"], "pressure": lambda b: b["p"] / 1e5, "gas": lambda b: b["Y"],
            "mach": lambda b: mach(run_of(name), b), "speed": lambda b: np.hypot(b["u"], b["w"])}[what]
    return grid(path, box, h, pick)


def solids(ax, name, base, lw=0.9):
    for shape in outlines(name):
        ax.add_patch(PathPatch(shape, facecolor=METAL, edgecolor=EDGE, lw=lw, zorder=3))
    s, r = np.array(run_of(name).handoff["bullet"]["outline_m"]).T * 1e3
    pts = np.column_stack([np.r_[s, s[::-1]] + base, np.r_[r, -r[::-1]]])
    ax.add_patch(PathPatch(Line(pts, closed=True), facecolor=BRASS, edgecolor="#fff1d8", lw=lw, zorder=4))


def panel(ax, name, ms, box, what, cmap, norm, h=0.2, lw=0.9):
    t, path = nearest(name, ms)
    v, base = field(name, path, box, h, what)
    im = ax.imshow(v, extent=box, origin="lower", cmap=cmap, norm=norm, interpolation="bicubic", aspect="equal", zorder=1)
    solids(ax, name, base, lw)
    ax.set(xlim=box[:2], ylim=box[2:], xticks=[], yticks=[])
    for s in ax.spines.values():
        s.set_visible(False)
    return im, t


def canvas(width, box, rows=1, top=0.0, bottom=0.0, gap=0.0):
    """A figure whose panels fit `box` exactly; top, bottom and gap in inches."""
    each = width * (box[3] - box[2]) / (box[1] - box[0])
    height = top + bottom + rows * each + (rows - 1) * gap
    fig = plt.figure(figsize=(width, height))
    axes = [fig.add_axes([0, (bottom + (rows - 1 - r) * (each + gap)) / height, 1, each / height]) for r in range(rows)]
    return fig, axes


def save(fig, name, dpi=150):
    path = HERE / f"{name}.png"
    fig.savefig(path, dpi=dpi)
    plt.close(fig)
    subprocess.run(["magick", path, "-strip", "-define", "png:compression-level=9", "-colors", "256", f"PNG8:{path}"], check=True)
    print(path.name, path.stat().st_size // 1024, "kB")


SPEED = Normalize(0, 1100)
TEMP = Normalize(295, 1250)


def hero():
    box = (-34, 300, -48, 48)
    fig, (ax,) = canvas(13, box)
    panel(ax, "traditional", 0.60, box, "temperature", HEAT, TEMP, h=0.15)
    save(fig, "hero")


def film():
    """The shot as an animation"""
    box = (-34, 262, -40, 40)
    with tempfile.TemporaryDirectory() as tmp:
        shown = [s for s in slices("traditional") if s[0] < 1.35]
        for n, (t, _) in enumerate(shown):
            fig, (ax,) = canvas(9, box, bottom=0.42)
            im, _ = panel(ax, "traditional", t, box, "temperature", HEAT, TEMP, h=0.25)
            fig.text(0.015, 0.05, f"{t:+.2f} ms", fontsize=14, color=INK)
            fig.text(0.985, 0.05, "Gas temperature. Dark is outside air, white is hottest", fontsize=11, color=SOFT, ha="right")
            fig.savefig(f"{tmp}/{n:03d}.png", dpi=100)
            plt.close(fig)
        out = HERE / "shot.gif"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "12", "-i", f"{tmp}/%03d.png", "-vf",
                        "tpad=stop_mode=clone:stop_duration=1,split[a][b];[a]palettegen=max_colors=96:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle", str(out)], check=True)
        print(out.name, out.stat().st_size // 1024, "kB", len(shown), "frames")


def steps():
    box = (-34, 262, -30, 30)
    told = ((-0.06, "Still in the barrel. Only the air it pushes ahead has moved."),
            (0.09, "Out of the barrel. Hot gas bursts into the blast chamber and overtakes the bullet."),
            (0.36, "In the baffles. The bullet partly plugs each bore, so gas is held behind it."),
            (0.90, "Gone. The can keeps emptying for several more milliseconds."))
    fig, axes = canvas(12, box, rows=4, bottom=0.1, gap=0.5, top=0.5)
    for ax, (ms, text) in zip(axes, told):
        _, t = panel(ax, "traditional", ms, box, "temperature", HEAT, TEMP)
        ax.text(0.012, 1.05, f"{t:+.2f} ms", transform=ax.transAxes, fontsize=13, color=BRASS, weight="bold")
        ax.text(0.10, 1.05, text, transform=ax.transAxes, fontsize=13)
    save(fig, "steps", 130)


def fields():
    box = (-34, 262, -26, 26)
    fig, axes = canvas(12, box, rows=4, bottom=0.1, gap=0.62, top=0.62)
    kinds = (("pressure", "Pressure, bar", COLD, LogNorm(0.8, 25), [1, 3, 10, 25], ["1", "3", "10", "25"]),
             ("temperature", "Temperature, K", HEAT, TEMP, [300, 600, 900, 1200], None),
             ("mach", "Mach number", COLD, Normalize(0, 2.5), [0, 1, 2], None),
             ("schlieren", "Density change (a computed schlieren)", GREY, Normalize(0, 1), None, None))
    height = fig.get_figheight()
    for ax, (what, label, cmap, norm, ticks, names) in zip(axes, kinds):
        im, _ = panel(ax, "traditional", 0.36, box, what, cmap, norm)
        top = ax.get_position().y1
        fig.text(0.012, top + 0.14 / height, label, fontsize=13)
        if ticks:
            cax = fig.add_axes([0.72, top + 0.26 / height, 0.265, 0.1 / height])
            c = fig.colorbar(im, cax=cax, orientation="horizontal", ticks=ticks)
            c.outline.set_visible(False)
            cax.minorticks_off()
            cax.set_xticks(ticks, names or [str(k) for k in ticks])
            cax.tick_params(length=0, labelsize=9, pad=2)
    save(fig, "fields", 130)


def cells(ax, path, box, lw, least=0.0):
    """The solver's real cells: each one that no finer one covers"""
    _, _, boxes = read_slice(path)
    tint = ["#25313d", "#2b4257", "#2f5877", "#2f789c", "#2fa0b4", "#74cda0", "#d6dd77", "#ffb454"]
    for b in sorted(boxes, key=lambda b: b["lev"]):
        d = b["dx"] * 1e3
        nk, ni = b["V"].shape
        z0, x0 = b["z0"] * 1e3, b["x0"] * 1e3
        if z0 > box[1] or z0 + nk * d < box[0] or x0 > box[3] or x0 + ni * d < box[2]:
            continue
        ax.add_patch(Rectangle((z0, x0), nk * d, ni * d, facecolor=BACK, edgecolor="none", zorder=1 + b["lev"] / 10))
        if d < least:
            ax.add_patch(Rectangle((z0, x0), nk * d, ni * d, facecolor=tint[b["lev"]], alpha=0.55, edgecolor="none", zorder=1.02 + b["lev"] / 10))
            continue
        lines = [[(z0 + k * d, x0), (z0 + k * d, x0 + ni * d)] for k in range(nk + 1)] + [[(z0, x0 + i * d), (z0 + nk * d, x0 + i * d)] for i in range(ni + 1)]
        ax.add_collection(LineCollection(lines, colors=tint[b["lev"]], linewidths=lw, zorder=1.05 + b["lev"] / 10))


def mesh():
    wide = (-330, 520, -230, 230)
    t, path = nearest("traditional", 0.30)
    base = read_slice(path)[1] * 1e3
    gaps = [c["z_to_mm"] for c in run_of("traditional").geometry["chambers"]]
    at = min(gaps, key=lambda z: abs(z - base - 9))
    close = (at - 17, at + 17, -9.2, 9.2)
    fig = plt.figure(figsize=(13, 3.95))
    for where, box, lw, metal in (([0.0, 0.0, 0.495, 0.88], wide, 0.35, 0.6), ([0.505, 0.0, 0.495, 0.88], close, 0.55, 1.4)):
        ax = fig.add_axes(where)
        cells(ax, path, box, lw, least=0.9 if box is wide else 0)
        solids(ax, "traditional", base, metal)
        ax.set(xlim=box[:2], ylim=box[2:], xticks=[], yticks=[], aspect="equal")
        for s in ax.spines.values():
            s.set_visible(False)
    fig.text(0.005, 0.925, "The can in outside air. Lighter blocks have smaller cells", fontsize=13)
    fig.text(0.51, 0.925, "One baffle bore, every cell drawn", fontsize=13)
    save(fig, "mesh", 130)


def blast():
    fig = plt.figure(figsize=(13, 3.1))
    for n, (name, title) in enumerate((("bare", "Bare muzzle"), ("traditional", "Baffled can"), ("flow-through", "Flow-through can"))):
        ax = fig.add_axes([n / 3 + 0.002, 0.0, 1 / 3 - 0.004, 0.88])
        run = run_of(name)
        exit_mm = run.exit_z * 1e3
        view = (exit_mm - 170, exit_mm + 230, -125, 125)
        _, t = panel(ax, name, 0.28 if name == "bare" else 0.85, view, "schlieren", GREY, Normalize(0, 1), h=0.5, lw=0.7)
        ax.text(0.03, 1.03, f"{title}, {t:.2f} ms", transform=ax.transAxes, fontsize=13)
    save(fig, "blast", 130)


def look(array, z, x, box, h):
    """Bilinear values of `array` at points in mm"""
    return ndimage.map_coordinates(array, [(x - box[2]) / h - 0.5, (z - box[0]) / h - 0.5], order=1, mode="nearest")


def trace(name, last, h=0.25, parts=25):
    """Gas carried by the flow on the cut: (ms, bullet base, points per frame, which are propellant gas).

    Velocity is blended between saved slices. A point that would enter metal slides along it instead.
    """
    shown = [s for s in slices(name) if s[0] < last]
    box = (-396, 262, -40, 40)
    rng = np.random.default_rng(1)

    def load(path):
        v = [grid(path, box, h, lambda b, k=k: b[k])[0] for k in ("u", "w")]
        open_, base = grid(path, box, h, lambda b: np.ones_like(b["V"]), fill=False)
        return *v, np.isnan(open_).astype(float), base

    now = load(shown[0][1])
    z, x = rng.uniform(box[0], box[1], 400000), rng.uniform(box[2], box[3], 400000)
    y = grid(shown[0][1], box, h, lambda b: b["Y"])[0]
    can = run_of(name).geometry
    gas = look(y, z, x, box, h) > 0.5
    bore = (np.abs(x) < 4.4) & (z < now[3] - 0.3) & gas
    air = (z > can["muzzle_z_mm"]) & (z < can["front_z_mm"]) & (np.abs(x) < can["od_mm"] / 2) & ~gas
    keep = (bore & (rng.random(z.size) < 0.55)) | (air & (rng.random(z.size) < 0.10))
    keep &= look(now[2], z, x, box, h) < 0.3
    z, x, gas = z[keep], x[keep], gas[keep]
    frames = [(shown[0][0], now[3], z.copy(), x.copy())]
    for (t0, _), (t1, path) in zip(shown, shown[1:]):
        then = load(path)
        dt = (t1 - t0) / parts
        for n in range(parts):
            f = (n + 0.5) / parts
            u, w = (look(now[k], z, x, box, h) * (1 - f) + look(then[k], z, x, box, h) * f for k in (0, 1))
            wall = now[2] if f < 0.5 else then[2]
            # u is across the bore and w along it; m/s times ms is mm
            z1, x1 = z + w * dt, x + u * dt
            hit = look(wall, z1, x1, box, h) > 0.5
            along = hit & (look(wall, z1, x, box, h) <= 0.5)
            across = hit & ~along & (look(wall, z, x1, box, h) <= 0.5)
            z, x = np.where(hit & ~along, z, z1), np.where(hit & ~across, x, x1)
            if (n + 1) % 5 == 0:
                frames.append((t0 + (n + 1) * dt, now[3] + (then[3] - now[3]) * (n + 1) / parts, z.copy(), x.copy()))
        now = then
    return frames, gas


GAS, AIR = "#ff9d3c", "#59b8e6"


def dots(ax, name, frames, gas, n, tail=5, size=1.0):
    _, base, z, x = frames[n]
    for a in range(max(0, n - tail), n):
        ends = np.stack([np.column_stack(frames[a][2:]), np.column_stack(frames[a + 1][2:])], 1)
        for who, colour in ((~gas, AIR), (gas, GAS)):
            ax.add_collection(LineCollection(ends[who], colors=colour, linewidths=0.6 * size, alpha=0.5 * (a - n + tail + 1) / tail, zorder=2))
    for who, colour in ((~gas, AIR), (gas, GAS)):
        ax.scatter(z[who], x[who], s=1.6 * size, c=colour, linewidths=0, zorder=2.5)
    solids(ax, name, base)
    ax.set(xlim=(-34, 262), ylim=(-40, 40), xticks=[], yticks=[])
    for s in ax.spines.values():
        s.set_visible(False)


def particles():
    """Propellant gas and the can's own air, followed through the shot"""
    box = (-34, 262, -40, 40)
    frames, gas = trace("traditional", 1.35)
    print(gas.sum(), "gas", (~gas).sum(), "air")
    with tempfile.TemporaryDirectory() as tmp:
        for n in range(0, len(frames), 5):
            fig, (ax,) = canvas(9, box, bottom=0.42)
            dots(ax, "traditional", frames, gas, n)
            fig.text(0.015, 0.05, f"{frames[n][0]:+.2f} ms", fontsize=14, color=INK)
            fig.text(0.80, 0.05, "Propellant gas", fontsize=11, color=GAS, ha="right")
            fig.text(0.985, 0.05, "Air from the can", fontsize=11, color=AIR, ha="right")
            fig.savefig(f"{tmp}/{n // 5:03d}.png", dpi=100)
            plt.close(fig)
        out = HERE / "particles.gif"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "12", "-i", f"{tmp}/%03d.png", "-vf",
                        "tpad=stop_mode=clone:stop_duration=1,split[a][b];[a]palettegen=max_colors=32:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle", str(out)], check=True)
        print(out.name, out.stat().st_size // 1024, "kB")


def streamlines():
    """Direction and speed of the flow at one moment"""
    box, h = (-34, 262, -30, 30), 0.25
    fig, axes = canvas(12, box, rows=2, bottom=0.1, gap=0.5, top=0.62)
    height = fig.get_figheight()
    for ax, (name, title) in zip(axes, (("traditional", "Baffled can"), ("flow-through", "Flow-through can"))):
        t, path = nearest(name, 0.60)
        (u, base), (w, _) = (grid(path, box, h, lambda b, k=k: b[k], fill=False) for k in ("u", "w"))
        z, x = box[0] + h * (np.arange(u.shape[1]) + 0.5), box[2] + h * (np.arange(u.shape[0]) + 0.5)
        speed = np.hypot(u, w)
        still = ~(speed > 12)
        lines = ax.streamplot(z, x, np.ma.array(w, mask=still), np.ma.array(u, mask=still), color=np.ma.array(speed, mask=still), cmap=COLD, norm=Normalize(-150, 900),
                              density=(7, 2.6), linewidth=0.8, arrowsize=0.55, minlength=0.03, zorder=2)
        solids(ax, name, base)
        ax.set(xlim=box[:2], ylim=box[2:], xticks=[], yticks=[])
        for s in ax.spines.values():
            s.set_visible(False)
        fig.text(0.012, ax.get_position().y1 + 0.14 / height, f"{title}, {t:.2f} ms", fontsize=13)
    cax = fig.add_axes([0.72, 1 - 0.3 / height, 0.265, 0.1 / height])
    c = fig.colorbar(lines.lines, cax=cax, orientation="horizontal", ticks=[0, 300, 600, 900])
    c.outline.set_visible(False)
    cax.set_xlim(0, 900)
    cax.tick_params(length=0, labelsize=9, pad=2)
    fig.text(0.71, 1 - 0.3 / height, "Speed, m/s", fontsize=11, color=SOFT, ha="right")
    save(fig, "streamlines", 130)


ALL = {f.__name__: f for f in (hero, film, steps, fields, particles, streamlines, mesh, blast)}
if __name__ == "__main__":
    for name in sys.argv[1:] or ALL:
        ALL[name]()
