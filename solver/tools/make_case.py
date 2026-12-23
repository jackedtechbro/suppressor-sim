"""Write a solver input file for a geometry folder.

kit mode repeats the OpenFOAM kit's start: no bullet, propellant properties everywhere, the bore full of
muzzle-exit gas. bullet mode starts from a barrel-model handoff.json.
"""
import argparse
import json
import os
import re
from array import array
from math import ceil, hypot
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = 0.024  # coarsest cell, m
KIT_GAS = {"gamma": 1.24, "R": 346.43594241666665}


def outer_radius(stl):
    """Largest distance from the bore axis, in m."""
    data = stl.read_bytes()
    n = int.from_bytes(data[80:84], "little")
    if len(data) == 84 + 50 * n:
        xyz = array("f", b"".join(data[84 + 50 * i + 12:84 + 50 * i + 48] for i in range(n)))
    else:
        xyz = [float(v) for m in re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data) for v in m]
    if not len(xyz):
        raise SystemExit(f"{stl}: no triangles found")
    return max(map(hypot, xyz[0::3], xyz[1::3])) / 1e3


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("geometry", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--mode", choices=("kit", "bullet"), default="kit")
    ap.add_argument("--handoff", type=Path)
    ap.add_argument("--fine-level", type=int, default=5, help="24 mm / 2^n in the bore and can")
    ap.add_argument("--jet-level", type=int, default=3)
    ap.add_argument("--path-level", type=int, default=0, help="level along the bullet's path past the exit")
    ap.add_argument("--path-length", type=float, default=0.15, help="m past the exit")
    ap.add_argument("--stop", type=float, default=7.5e-3)
    ap.add_argument("--slice-dt", type=float, default=2.5e-4)
    ap.add_argument("--field-dt", type=float, default=4e-5, help="3D output interval, s; 0 turns it off")
    ap.add_argument("--field-dt-late", type=float, default=2.5e-4)
    ap.add_argument("--field-switch", type=float, default=1e-3, help="s after which the late interval applies")
    ap.add_argument("--field-level", type=int, default=4)
    ap.add_argument("--max-wall", type=float, default=6 * 3600, help="s")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="extra input line")
    a = ap.parse_args()

    g = json.loads((a.geometry / "geometry.json").read_text())
    missing = [k for k in ("muzzle_z_mm", "front_z_mm", "barrel_length_mm", "barrel_bore_mm") if g.get(k) is None]
    if missing:
        raise SystemExit(f"{a.geometry}/geometry.json: missing {', '.join(missing)}")
    muzzle = g["muzzle_z_mm"] / 1e3
    breech = muzzle - g["barrel_length_mm"] / 1e3
    has_can = (a.geometry / "can.stl").exists()
    exit_z = g["front_z_mm"] / 1e3 if has_can else muzzle
    # A joined mount can stick out behind the can's rear face.
    rear = min(0.0, (g.get("rear_z_mm") or 0) / 1e3) - 0.002
    # Every variant is meshed as far as the longest can, like the kit.
    ref = max(exit_z, muzzle + 0.1653)
    zlo = breech - 0.03
    nz = 8 * ceil((ref + 0.40 - zlo) / BASE / 8)
    half = 20 * BASE
    rel = lambda p: os.path.relpath(p.resolve(), ROOT)
    top = max(a.fine_level, a.jet_level, a.path_level)

    zones = {
        "far": ("box", [-0.34, -0.34, muzzle - 0.06, 0.34, 0.34, ref + 0.34], 1),
        "near": ("sphere", [0, 0, exit_z, 0.17], 2),
        "jet": ("cyl", [0.04, exit_z - 0.005, exit_z + 0.12], a.jet_level),
        # Its edge falls inside the barrel wall, where nothing flows.
        "bore": ("cyl", [g["barrel_bore_mm"] / 2e3 + 0.0008, breech - 0.004, muzzle + 0.002], a.fine_level),
    }
    if has_can:
        zones["can"] = ("cyl", [outer_radius(a.geometry / "can.stl") + 0.001, rear, exit_z + 0.002], a.fine_level)
    if a.path_level:
        zones["path"] = ("cyl", [0.009, exit_z - 0.005, exit_z + a.path_length], a.path_level)

    s = 0.000113  # kit probes sit just off the axis
    r2 = 2 ** -0.5
    probes = {}
    for r in (0.15, 0.30):
        n = f"r{round(r * 1000)}"
        probes[n + "_a0"] = [s, s, exit_z + r]
        probes[n + "_a45"] = [r * r2 + s, s, exit_z + r * r2]
        probes[n + "_a90"] = [r + s, s, exit_z]
    probes["lat300_muzzle"] = [0.30 + s, s, muzzle]
    probes |= {"breech": [s, s, breech + 0.003], "mid": [s, s, breech + g["barrel_length_mm"] / 2e3],
               "muzzle": [s, s, muzzle - 0.003]}

    stl = [a.geometry / "barrel.stl"] + ([a.geometry / "can.stl"] if has_can else [])
    p = {
        "amr.n_cell": [40, 40, nz], "amr.max_level": top, "amr.ref_ratio": [2] * max(top, 1), "amr.blocking_factor": 8,
        "amr.max_grid_size": 32 if has_can else 16, "amr.n_error_buf": 0, "amr.grid_eff": 0.95,
        "geometry.coord_sys": 0, "geometry.is_periodic": [0, 0, 0],
        "geometry.prob_lo": [-half, -half, zlo], "geometry.prob_hi": [half, half, zlo + nz * BASE],
        "solid.stl": [rel(f) for f in stl],
        "run.stop_time": a.stop, "run.slice_dt": a.slice_dt, "run.wall_limit_s": a.max_wall, "run.diag_int": 200,
        "run.plane_z": exit_z, "run.out": rel(a.output.with_suffix("")),
        "refine.zones": list(zones),
    }
    for name, (kind, v, level) in zones.items():
        p[f"refine.{name}.{kind}"] = v
        p[f"refine.{name}.level"] = level
    if a.field_dt > 0:
        r = zones["can"][1][0] if has_can else 0.025
        p |= {"field.box": [-r, -r, min(rear, muzzle - 0.02), r, r, exit_z + 0.03], "field.level": a.field_level,
              "field.dt": a.field_dt, "field.dt_late": a.field_dt_late, "field.switch_time": a.field_switch}
    if a.mode == "kit":
        m = json.loads((ROOT / "reference/openfoam-kit/summary.json").read_text())["bare"]["muzzle_state"]
        p |= {"gas.gamma_air": KIT_GAS["gamma"], "gas.R_air": KIT_GAS["R"], "gas.gamma_gas": KIT_GAS["gamma"],
              "gas.R_gas": KIT_GAS["R"], "gas.p_ambient": 101325, "gas.T_ambient": 300,
              "init.regions": "bore", "init.bore.cyl": [0.0056, breech - 0.001, muzzle], "init.bore.p": m["p_Pa"],
              "init.bore.T": m["T_K"], "init.bore.Y": 1, "init.bore.w0": 0, "init.bore.w1": 320.04}
    else:
        p |= {"bullet.handoff": rel(a.handoff), "bullet.muzzle_z": muzzle}
    p["probe.names"] = list(probes)
    p |= {f"probe.{k}": v for k, v in probes.items()}

    p |= dict(kv.split("=", 1) for kv in a.set)

    a.output.parent.mkdir(parents=True, exist_ok=True)
    fmt = lambda v: f"{v:.10g}" if isinstance(v, float) else str(v)
    a.output.write_text("# Run from the repo root. Written by solver/tools/make_case.py.\n" + "".join(
        f"{k} = {' '.join(map(fmt, v)) if isinstance(v, list) else fmt(v)}\n" for k, v in p.items()))


if __name__ == "__main__":
    main()
