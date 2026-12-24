"""Free-jet validation against published measurements: jets.py [--cells N] [--reuse] [--set KEY=VALUE] [case ...]

Quarter model, 9 mm nozzle. --cells is the number of cells across the nozzle diameter (12 or 24).
"""
import argparse
import csv
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
from slices import read_slice  # noqa: E402

ROOT = HERE.parents[1]
EXE = os.environ.get("SSIM_SOLVER", ROOT / "solver/build/ssim_solver")
REF = ROOT / "reference" / "free-jets"
D, G, R, PA, TA = 0.009, 1.4, 287.05, 101325.0, 293.0

# Exit Mach number, static temperature over ambient, exit pressure over ambient, run time in D/U, reference.
CASES = {
    "ma05": (0.513, 0.950, 1.0, 130, "arn2_ma05"),
    "ma09": (0.985, 0.835, 1.0, 130, "arn2_ma09"),
    "m2_314K": (2.0, 170.4 / TA, 1.0, 160, "seiner_m2_314K"),
    "m2_755K": (2.0, 429.0 / TA, 1.0, 160, "seiner_m2_755K"),
    "m2_1116K": (2.0, 657.0 / TA, 1.0, 160, "seiner_m2_1116K"),
    "disk_npr10": (1.01, 0.83, 5.283, 60, None),
    "disk_npr30": (1.01, 0.83, 15.85, 60, None),
}


def run(name, cells, extra, tag=""):
    m, tr, pr, tend, _ = CASES[name]
    u = m * np.sqrt(G * R * tr * TA)
    top = {12: 2, 24: 3, 48: 4}[cells]
    dx = D / 3
    out = ROOT / "solver/runs/jets" / f"{name}_{cells}{tag}"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("slice_*.bin"):
        f.unlink()
    p = {"amr.n_cell": "24 24 96", "amr.max_level": top, "amr.blocking_factor": 8, "amr.max_grid_size": 16,
         "amr.n_error_buf": 0, "amr.grid_eff": 0.9, "amr.v": 0, "amrex.v": 0, "geometry.coord_sys": 0,
         "geometry.is_periodic": "0 0 0", "geometry.prob_lo": f"0 0 {-2 * D}", "geometry.prob_hi": f"{24 * dx} {24 * dx} {30 * D}",
         "bc.lo": "wall wall inflow", "bc.hi": "ambient ambient ambient",
         "inflow.radius": D / 2, "inflow.p": pr * PA, "inflow.T": tr * TA, "inflow.w": u,
         "gas.gamma_air": G, "gas.R_air": R, "gas.p_ambient": PA, "gas.T_ambient": TA,
         "solid.tubes": "nozzle", "solid.nozzle": f"{D / 2} {0.6 * D} -1 0",
         "refine.zones": "far mid near", "refine.far.cyl": f"{4 * D} {-3 * D} {40 * D}", "refine.far.level": 1,
         "refine.mid.cyl": f"{2 * D} {-3 * D} {40 * D}", "refine.mid.level": 2,
         "refine.near.cyl": f"{1.1 * D} {-3 * D} {(16 if pr < 2 else 6) * D}", "refine.near.level": top,
         "turb.model": "ke", "turb.intensity": 0.01, "turb.length": 0.07 * D,
         "run.stop_time": tend * D / u, "run.slice_dt": tend * D / u / 8, "run.diag_int": 1000, "run.out": out}
    p.update(kv.split("=", 1) for kv in extra)
    log = subprocess.run([EXE, *(f"{k}={v}" for k, v in p.items())], capture_output=True, text=True)
    (out / "log.txt").write_text(log.stdout + log.stderr)
    if log.returncode:
        sys.exit(f"{name}: {(log.stdout + log.stderr)[-800:]}")
    return out


def axis(path):
    """z/D and the finest-level values of w and p next to the axis."""
    _, _, boxes = read_slice(path)
    best = {}
    for b in boxes:
        if b["i0"] != 0:
            continue
        for k in range(b["V"].shape[0]):
            z = b["z0"] + (k + 0.5) * b["dx"]
            best[(b["lev"], round(z / b["dx"] * 2))] = (z / D, b["dx"], b["w"][k, 0], b["p"][k, 0])
    rows = np.array(sorted(best.values()))
    keep = [r for r in rows if not any(q[1] < r[1] and abs(q[0] - r[0]) * D < 0.5 * r[1] for q in rows[max(0, np.searchsorted(rows[:, 0], r[0]) - 6):][:12])]
    return np.array(keep)


def crossing(x, u, level):
    """Last place where u falls through the level."""
    i = np.where((u[:-1] >= level) & (u[1:] < level))[0]
    if not len(i):
        return np.nan
    i = i[-1]
    return x[i] + (u[i] - level) / (u[i] - u[i + 1]) * (x[i + 1] - x[i])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cells", type=int, default=12)
    ap.add_argument("--jobs", type=int, default=1, help="cases to run side by side")
    ap.add_argument("--tag", default="", help="suffix for the output folders")
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--set", action="append", default=[])
    ap.add_argument("cases", nargs="*")
    a = ap.parse_args()
    names = a.cases or list(CASES)
    if not a.reuse:
        with ThreadPoolExecutor(a.jobs) as pool:
            list(pool.map(lambda n: run(n, a.cells, a.set, a.tag), names))
    for name in names:
        out = ROOT / "solver/runs/jets" / f"{name}_{a.cells}{a.tag}"
        files = sorted(out.glob("slice_*.bin"))
        m, tr, pr, _, ref = CASES[name]
        uj = m * np.sqrt(G * R * tr * TA)
        curves = [axis(f) for f in files[-3:]]
        if ref is None:
            npr = pr * (1 + 0.2 * m * m) ** 3.5
            pos = []
            for c in curves:
                s = c[(c[:, 0] > 0.2) & (c[:, 0] < 6)]
                pos.append(s[np.argmax(np.diff(s[:, 3]) / s[:-1, 3]), 0])
            want = 0.645 * np.sqrt(npr)
            print(f"{name} {a.cells}: Mach disk {pos[-1]:.2f} D, Crist {want:.2f} D ({100 * (pos[-1] / want - 1):+.0f}%), earlier {pos[:-1]}", flush=True)
            continue
        with open(REF / f"{ref}.csv") as f:
            rows = [r for r in csv.DictReader(f)]
        x = np.array([float(r["x_over_D"]) for r in rows])
        u = np.array([float(r["u_over_Uj"]) if "u_over_Uj" in r else float(r["u_m_per_s"]) for r in rows])
        x, u = x[u > 0], u[u > 0]
        u = u / u[(x < 3)].mean()
        parts = []
        for lev in (0.95, 0.9, 0.8, 0.7, 0.6, 0.5):
            e = crossing(x, u, lev)
            s = [crossing(c[:, 0], c[:, 2] / uj, lev) for c in curves]
            if np.isfinite(e):
                parts.append(f"{lev}: {s[-1]:.1f}/{e:.1f} ({100 * (s[-1] / e - 1):+.0f}%, was {s[0]:.1f})")
        print(f"{name} {a.cells}: x/D where U/Uj falls to  " + "; ".join(parts), flush=True)


if __name__ == "__main__":
    main()
