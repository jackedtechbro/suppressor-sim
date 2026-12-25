"""Solver test cases: python3 run_tests.py [name ...]"""
import csv
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
from slices import axis_line, read_slice  # noqa: E402

EXE = HERE.parent / "build" / "ssim_solver"
OUT = HERE.parent / "runs" / "tests"
G, R = 1.4, 287.05
RESULTS = []


def run(name, **args):
    out = OUT / name
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("slice_*.bin"):
        f.unlink()
    cmd = [str(EXE)]
    defaults = {"amr.max_level": 0, "amr.blocking_factor": 8, "amr.max_grid_size": 32, "amr.v": 0,
                "run.out": out, "run.diag_int": 20, "run.slice_dt": 1e9, "geometry.coord_sys": 0,
                "amrex.v": 0}
    for k, v in (defaults | {k.replace("__", "."): v for k, v in args.items()}).items():
        cmd.append(f"{k}=" + (" ".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v)))
    log = subprocess.run(cmd, capture_output=True, text=True)
    (out / "log.txt").write_text(log.stdout + log.stderr)
    if log.returncode:
        raise RuntimeError(f"{name} failed:\n" + (log.stdout + log.stderr)[-1500:])
    with open(out / "diag.csv") as f:
        rows = list(csv.DictReader(f))
    diag = {k: np.array([float(r[k]) for r in rows]) for k in rows[0]}
    return out, diag


def last_slice(out):
    return sorted(out.glob("slice_*.bin"))[-1]


def check(name, ok, detail):
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)


def exact_riemann(l, r, x_over_t, g=G):
    """Exact (rho, u, p) for left/right (rho, u, p), including a vacuum in the middle."""
    (rl, ul, pl), (rr, ur, pr) = l, r
    cl, cr = np.sqrt(g * pl / rl), np.sqrt(g * pr / rr)
    s = np.asarray(x_over_t, float)
    rho, u, p = (np.empty_like(s) for _ in range(3))

    def fan(rk, uk, pk, ck, sg):
        c = 2 / (g + 1) * (ck + sg * (g - 1) / 2 * (uk - s))
        c = np.maximum(c, 0)
        return rk * (c / ck) ** (2 / (g - 1)), s + sg * c, pk * (c / ck) ** (2 * g / (g - 1))

    if ur - ul >= 2 * (cl + cr) / (g - 1):
        a, b = fan(rl, ul, pl, cl, 1), fan(rr, ur, pr, cr, -1)
        hl, tl = ul - cl, ul + 2 * cl / (g - 1)
        tr, hr = ur - 2 * cr / (g - 1), ur + cr
        for out, k in ((rho, 0), (u, 1), (p, 2)):
            out[:] = np.select([s < hl, s < tl, s < tr, s < hr], [l[k], a[k], 0 if k != 1 else s, b[k]], r[k])
        return rho, u, p

    def f(ps, rk, pk, ck):
        if ps > pk:
            return (ps - pk) * np.sqrt(2 / ((g + 1) * rk) / (ps + (g - 1) / (g + 1) * pk))
        return 2 * ck / (g - 1) * ((ps / pk) ** ((g - 1) / (2 * g)) - 1)

    lo, hi = 1e-12 * min(pl, pr), 100 * max(pl, pr)
    for _ in range(200):
        pm = 0.5 * (lo + hi)
        lo, hi = (pm, hi) if f(pm, rl, pl, cl) + f(pm, rr, pr, cr) + ur - ul < 0 else (lo, pm)
    us = 0.5 * (ul + ur) + 0.5 * (f(pm, rr, pr, cr) - f(pm, rl, pl, cl))
    for side, (rk, uk, pk), ck, sg in ((s <= us, l, cl, 1), (s > us, r, cr, -1)):
        if pm > pk:
            q = pm / pk
            a = (g - 1) / (g + 1)
            rs, sh = rk * (q + a) / (a * q + 1), uk - sg * ck * np.sqrt((g + 1) / (2 * g) * q + (g - 1) / (2 * g))
            outside = sg * (s - sh) < 0
            vals = [np.where(outside, a_, b_) for a_, b_ in ((rk, rs), (uk, us), (pk, pm))]
        else:
            rs, cs = rk * (pm / pk) ** (1 / g), ck * (pm / pk) ** ((g - 1) / (2 * g))
            ff = fan(rk, uk, pk, ck, sg)
            head, tail = sg * (s - (uk - sg * ck)) < 0, sg * (s - (us - sg * cs)) > 0
            vals = [np.where(head, a_, np.where(tail, b_, c_))
                    for a_, b_, c_ in ((rk, rs, ff[0]), (uk, us, ff[1]), (pk, pm, ff[2]))]
        for out, v in zip((rho, u, p), vals):
            out[side] = v[side]
    return rho, u, p


def shock_tube(name, n, left, right, t, scheme="hancock", tube=False, limiter="vanleer"):
    w = 8 / n
    args = dict(amr__n_cell=[8, 8, n], geometry__prob_lo=[-w / 2, -w / 2, 0], geometry__prob_hi=[w / 2, w / 2, 1],
                geometry__is_periodic=[1, 1, 0], bc__lo=["wall", "wall", "outflow"], bc__hi=["wall", "wall", "outflow"])
    if tube:
        args.update(solid__tubes="t", solid__t=[0.0401, 9, -1, 9], amr__n_cell=[16, 16, n],
                    geometry__prob_lo=[-8 / n, -8 / n, 0], geometry__prob_hi=[8 / n, 8 / n, 1], geometry__is_periodic=[0, 0, 0])
    regs = {}
    for k, (rho, u, p), z0, z1 in (("a", left, -9, 0.5), ("b", right, 0.5, 9)):
        regs.update({f"init.{k}.box": [-9, -9, z0, 9, 9, z1], f"init.{k}.rho": rho, f"init.{k}.w": u, f"init.{k}.p": p})
    out, diag = run(name, **args, **regs, init__regions=["a", "b"], run__stop_time=t, run__scheme=scheme,
                    run__limiter=limiter, gas__p_ambient=1.0, gas__T_ambient=1.0, run__p_min=1e-12, run__rho_min=1e-12)
    _, _, q = axis_line(last_slice(out))
    rho, u, p = exact_riemann(left, right, (q["z"] - 0.5) / t)
    return np.mean(abs(q["rho"] - rho)), diag, q, (rho, u, p)


def test_sod():
    left, right = (1.0, 0.0, 1.0), (0.125, 0.0, 0.1)
    e = [shock_tube(f"sod_{n}", n, left, right, 0.2)[0] for n in (104, 200, 400)]
    check("Sod, density L1 error at 104/200/400 cells", e[1] < 0.006 and e[2] < 0.65 * e[1], "%.5f %.5f %.5f" % tuple(e))
    r = shock_tube("sod_rk2", 200, left, right, 0.2, scheme="rk2")[0]
    check("Sod with SSP-RK2", r < 0.006, "%.5f" % r)
    c = shock_tube("sod_tube", 200, left, right, 0.2, tube=True)[0]
    check("Sod inside a round cut-cell tube, 16 cells across", c < 1.3 * e[1], "%.5f (flat grid %.5f)" % (c, e[1]))


def test_vacuum():
    e = []
    for n in (200, 400):
        err, diag, q, _ = shock_tube(f"vacuum_{n}", n, (1.0, -8.0, 0.4), (1.0, 8.0, 0.4), 0.04)
        e.append(err)
    check("Vacuum Riemann problem, density L1 at 200/400 cells", e[1] < 0.75 * e[0] and e[0] < 0.03 and np.isfinite(q["p"]).all(),
          "%.5f %.5f, lowest density %.1e, floor used %d times" % (*e, q["rho"].min(), diag["fixes"][-1]))
    err, diag, q, _ = shock_tube("strong", 400, (1000.0, 0.0, 1000.0), (1.0, 0.0, 0.01), 0.008)
    check("1e5 pressure ratio stays positive", np.isfinite(q["p"]).all() and diag["fixes"][-1] == 0,
          "L1 %.4f of 1000, floor used %d times" % (err, diag["fixes"][-1]))


def sphere_case(n, name="sphere", **kw):
    h = 0.1
    return run(f"{name}_{n}", amr__n_cell=[n] * 3, geometry__prob_lo=[-h] * 3, geometry__prob_hi=[h] * 3,
               geometry__is_periodic=[0, 0, 0], bc__lo=["wall"] * 3, bc__hi=["wall"] * 3,
               solid__spheres="s", solid__s=[0, 0, 0.03, 0.025], init__regions="b", init__b__sphere=[0, 0, -0.04, 0.02],
               init__b__p=2e6, init__b__T=1500, run__stop_time=3e-4,
               probe__names=["front", "xp", "xm", "yp", "ym", "back"], probe__front=[1e-4, 1e-4, 0.0],
               probe__xp=[0.0401, 1e-4, 0.03], probe__xm=[-0.0401, 1e-4, 0.03], probe__yp=[1e-4, 0.0401, 0.03],
               probe__ym=[1e-4, -0.0401, 0.03], probe__back=[1e-4, 1e-4, 0.07], **kw)


def probes(out):
    a = np.genfromtxt(out / "probes.csv", delimiter=",", names=True)
    return {n: a[n] for n in a.dtype.names}


def test_sphere():
    runs = {n: sphere_case(n) for n in (32, 64, 96)}
    p = {n: probes(o) for n, (o, _) in runs.items()}
    peak = {n: [q[f"p_{k}"].max() / 1e5 for k in ("front", "xp", "back")] for n, q in p.items()}
    sym = max(np.max(abs(p[64]["p_xp"] / p[64][k] - 1)) for k in ("p_xm", "p_yp", "p_ym"))
    check("Blast around a cut-cell sphere is symmetric", sym < 1e-6, "largest mismatch %.1e" % sym)
    d1 = max(abs(a / b - 1) for a, b in zip(peak[32], peak[96]))
    d2 = max(abs(a / b - 1) for a, b in zip(peak[64], peak[96]))
    check("Sphere blast peaks converge (32/64/96 cells)", d2 < d1 and d2 < 0.12,
          "front/side/back bar: " + "; ".join("%d: %.2f %.2f %.2f" % (n, *v) for n, v in peak.items()))


def test_closed_box():
    out, d = sphere_case(32, "closed_box", amr__max_level=2, refine__zones=["a", "b"], refine__a__sphere=[0, 0, 0, 0.07],
                         refine__a__level=1, refine__b__box=[-0.03, -0.03, -0.05, 0.03, 0.02, 0.05], refine__b__level=2)
    m, e = (np.ptp(d[k]) / d[k][0] for k in ("mass_kg", "energy_J"))
    check("Closed box with cut cells and 3 levels keeps mass and energy", m < 1e-11 and e < 1e-11 and d["fixes"][-1] == 0,
          "relative drift: mass %.1e, energy %.1e" % (m, e))


def test_restart():
    """A stopped and resumed run has to reproduce an unbroken one bit for bit, turbulence and bullet included."""
    args = dict(amr__n_cell=[16, 16, 48], amr__max_level=1, geometry__prob_lo=[-0.012, -0.012, 0], geometry__prob_hi=[0.012, 0.012, 0.072],
                geometry__is_periodic=[0, 0, 0], refine__zones="z", refine__z__box=[-0.006, -0.006, 0.01, 0.006, 0.006, 0.05], refine__z__level=1,
                solid__tubes="t", solid__t=[0.0051, 9, 0.04, 0.045], init__regions="a", init__a__cyl=[0.0045, -1, 0.02], init__a__p=3e6,
                init__a__T=900, init__a__w=300, turb__model="ke", bullet__outline_s=[0, 0, 0.01, 0.01], bullet__outline_r=[0, 0.0045, 0.0045, 0],
                bullet__t=[0, 1], bullet__z=[0.02, 320.02], bullet__v=[320, 320], probe__names="p", probe__p=[1e-4, 1e-4, 0.06], run__stop_time=5e-5)
    whole, _ = run("restart_whole", **args)
    parts, _ = run("restart_parts", **args, run__max_step=60)
    keep = sorted(parts.glob("slice_*.bin"))
    parts, d = run("restart_parts", **args, run__restart=1)
    a, b = ((o / "probes.csv").read_bytes() == (whole / "probes.csv").read_bytes() for o in (parts, whole))
    same = a and b and last_slice(parts).read_bytes() == last_slice(whole).read_bytes()
    check("Restart reproduces an unbroken run exactly", same, "%d steps, stopped at 60, %d slices before the stop" % (d["step"][-1], len(keep)))


def test_nose_crossing():
    """The bullet's flat nose and base cross into a finer level and out again without upsetting the last slivers of gas."""
    parts, ok = [], True
    for n in (40, 44, 48):
        _, d = run(f"nose_{n}", amr__n_cell=[16, 16, n], amr__max_level=2, geometry__prob_lo=[-0.012, -0.012, 0],
                   geometry__prob_hi=[0.012, 0.012, 0.0015 * n], geometry__is_periodic=[0, 0, 0], amr__blocking_factor=4,
                   bc__lo=["wall"] * 3, bc__hi=["wall"] * 3, refine__zones=["a", "b"], refine__a__cyl=[0.007, 0.028, 0.044], refine__a__level=1,
                   refine__b__cyl=[0.007, 0.033, 0.039], refine__b__level=2, solid__tubes="t", solid__t=[0.0051, 9, -1, 9],
                   init__regions="g", init__g__cyl=[0.0052, -1, 0.02], init__g__p=3e6, init__g__T=900, init__g__w=300, turb__model="ke",
                   bullet__outline_s=[0, 0, 0.01, 0.01], bullet__outline_r=[0, 0.0045, 0.0045, 0],
                   bullet__t=[0, 1], bullet__z=[0.0125, 320.0125], bullet__v=[320, 320], run__stop_time=1e-4)
        drift = np.abs(d["mass_kg"] / d["mass_kg"][0] - 1).max()
        ok = ok and d["fixes"][-1] == 0 and drift < 1e-12
        parts.append("%.1e and %d fixes" % (drift, d["fixes"][-1]))
    check("Bullet nose crosses level boundaries (3 grid offsets)", ok, "mass drift " + ", ".join(parts))


def test_shoulder():
    """A tapered bullet passes a tight ring at a level boundary, where the two levels measure the last slivers differently."""
    parts, ok = [], True
    for end in (0.0336, 0.0351):
        _, d = run("shoulder", amr__n_cell=[16, 16, 40], amr__max_level=2, amr__blocking_factor=4, geometry__prob_lo=[-0.012, -0.012, 0],
                   geometry__prob_hi=[0.012, 0.012, 0.06], geometry__is_periodic=[0, 0, 0], bc__lo=["wall"] * 3, bc__hi=["wall"] * 3,
                   refine__zones=["a", "b"], refine__a__cyl=[0.008, 0.024, 0.046], refine__a__level=1, refine__b__cyl=[0.008, end, 0.042],
                   refine__b__level=2, solid__tubes=["t", "r"], solid__t=[0.0066, 9, -1, 9], solid__r=[0.00485, 9, 0.03, 0.038],
                   init__regions="g", init__g__cyl=[0.0067, -1, 0.02], init__g__p=3e6, init__g__T=900, init__g__w=300, turb__model="ke",
                   bullet__outline_s=[0, 0, 0.006, 0.009, 0.012, 0.012], bullet__outline_r=[0, 0.0045, 0.0045, 0.0038, 0.002, 0],
                   bullet__t=[0, 1], bullet__z=[0.0165, 320.0165], bullet__v=[320, 320], run__stop_time=7e-5)
        drift = np.abs(d["mass_kg"] / d["mass_kg"][0] - 1).max()
        ok = ok and d["fixes"][-1] == 0 and drift < 1e-12
        parts.append("%.1e and %d fixes" % (drift, d["fixes"][-1]))
    check("Bullet shoulder in a tight ring at a level boundary", ok, "mass drift " + ", ".join(parts))


def test_drop_zones():
    """Cells that are only needed around the bullet go away once it has passed, also across a restart."""
    args = dict(amr__n_cell=[16, 16, 48], amr__max_level=2, geometry__prob_lo=[-0.012, -0.012, 0], geometry__prob_hi=[0.012, 0.012, 0.072],
                geometry__is_periodic=[0, 0, 0], refine__zones=["z", "ring"], refine__z__box=[-0.006, -0.006, 0.01, 0.006, 0.006, 0.05],
                refine__z__level=1, refine__ring__cyl=[0.0058, 0.02, 0.028, 0.004], refine__ring__level=2, refine__ring__until_exit=1,
                solid__tubes="t", solid__t=[0.0051, 9, 0.02, 0.045], init__regions="a", init__a__cyl=[0.0045, -1, 0.02], init__a__p=3e6,
                init__a__T=900, init__a__w=300, turb__model="ke", bullet__outline_s=[0, 0, 0.01, 0.01], bullet__outline_r=[0, 0.0045, 0.0045, 0],
                bullet__t=[0, 1], bullet__z=[0.02, 320.02], bullet__v=[320, 320], probe__names="p", probe__p=[1e-4, 1e-4, 0.06], run__stop_time=9e-5)
    kept, a = run("drop_kept", **args)
    whole, b = run("drop_whole", **args, refine__drop_z=0.03)
    line = [l for l in (whole / "log.txt").read_text().splitlines() if l.startswith("bullet out")][0]
    step, change = int(line.split("step ")[1].split(",")[0]), float(line.split()[-1])
    parts, _ = run("drop_parts", **args, refine__drop_z=0.03, run__max_step=step + 20)
    parts, _ = run("drop_parts", **args, refine__drop_z=0.03, run__restart=1)
    same = (parts / "probes.csv").read_bytes() == (whole / "probes.csv").read_bytes()
    p, q = (np.genfromtxt(o / "probes.csv", delimiter=",", names=True) for o in (kept, whole))
    peak = q["p_p"].max() / p["p_p"].max() - 1
    check("Bullet-only cells are dropped after it passes", same and abs(change) < 1e-3 and abs(peak) < 0.02 and b["step"][-1] < a["step"][-1],
          "mass %+.1e, peak at the probe %+.2f%%, %d steps instead of %d, restart after the drop %s"
          % (change, 100 * peak, b["step"][-1], a["step"][-1], "identical" if same else "DIFFERS"))


def test_zones():
    """A long thin zone gets its finest level along its whole length, and a run that can't manage that refuses to start."""
    args = dict(amr__n_cell=[16, 16, 32], amr__max_level=4, geometry__prob_lo=[-0.256, -0.256, 0], geometry__prob_hi=[0.256, 0.256, 1.024],
                amr__n_error_buf=0, amr__grid_eff=0.7, geometry__is_periodic=[0, 0, 0], refine__zones=["ball", "bore"],
                refine__ball__sphere=[0, 0, 0.9, 0.05], refine__ball__level=4, refine__bore__cyl=[0.0053, 0.1, 0.9], refine__bore__level=4,
                run__max_step=1, run__stop_time=1e-3)
    out, _ = run("zones", **args)
    z = np.arange(0.101, 0.9, 0.002)
    fine = np.zeros(len(z), bool)
    for b in read_slice(last_slice(out))[2]:
        nz, nx = b["V"].shape
        if b["lev"] == 4 and b["x0"] < 1e-3 < b["x0"] + nx * b["dx"]:
            fine |= (z > b["z0"]) & (z < b["z0"] + nz * b["dx"])
    try:
        run("zones_short", **args, amr__max_grid_iterations=4)
        refused = False
    except RuntimeError as e:
        refused = "refinement zones" in str(e)
    check("Long thin zone is refined along its whole length", fine.all() and refused,
          "finest cells along %.0f%% of it, unfinished grid %s" % (100 * fine.mean(), "refused" if refused else "ACCEPTED"))


def piston(name, n, travel, speed, length=0.02, stop=None, closed=True):
    """A 9.02 mm flat piston in a 9 mm bore, n cells per 9.6 mm."""
    dx = 0.0096 / n
    nz = 8 * round(0.1152 / dx / 8)
    return run(name, amr__n_cell=[2 * n if n < 8 else n + (-n) % 8] * 2 + [nz],
               geometry__prob_lo=[-dx * (n + (-n) % 8) / 2] * 2 + [0], geometry__prob_hi=[dx * (n + (-n) % 8) / 2] * 2 + [nz * dx],
               geometry__is_periodic=[0, 0, 0], bc__lo=["wall"] * 3, bc__hi=["wall"] * 3,
               solid__tubes="t", solid__t=[0.0045, 9, -1, 9],
               bullet__outline_s=[0, 0, length, length], bullet__outline_r=[0, 0.00451, 0.00451, 0],
               bullet__t=[0, 1], bullet__z=[0.03, 0.03 + speed], bullet__v=[speed, speed],
               run__stop_time=stop or travel / speed, run__plane_z=0.04 + travel / 2, run__cfl=0.5)


def test_piston_mass():
    err, pv = [], []
    for n in (8, 16, 24):
        out, d = piston(f"piston_{n}", n, 0.015, 60.0)
        err.append(np.max(abs(d["mass_kg"] / d["mass_kg"][0] - 1)))
        _, base, q = axis_line(last_slice(out))
        ahead, L1, L0 = q["z"] > base + 0.021, 0.1152 - base - 0.02, 0.1152 - 0.05
        pv.append(q["p"][ahead].mean() / 101325 / (L0 / L1) ** G - 1)
    check("Piston in a closed tube keeps mass (8/16/24 cells)", max(err) < 1e-11, "relative error %.1e %.1e %.1e" % tuple(err))
    check("Piston compression against pV^1.4", abs(pv[-1]) < 0.05, "mean pressure off by " + " ".join("%.2f%%" % (100 * v) for v in pv))


def test_piston_shock():
    w, T, p0 = 320.0, 300.0, 101325.0
    c, rho0 = np.sqrt(G * R * T), p0 / R / T
    k = (G + 1) / 4 * w
    S = k + np.sqrt(k * k + c * c)
    p_front, p_back = p0 + rho0 * S * w, p0 * (1 - (G - 1) / 2 * w / c) ** (2 * G / (G - 1))
    rows = []
    for n in (8, 16, 32):
        t = 6e-5
        out, d = piston(f"piston_shock_{n}", n, 0, w, stop=t)
        _, base, q = axis_line(last_slice(out))
        nose = base + 0.02
        z, p = q["z"], q["p"]
        zs = 0.05 + S * t
        mid = (z > nose + 0.2 * (zs - nose)) & (z < nose + 0.8 * (zs - nose))
        cross = z[(z > nose) & (p > 0.5 * (p0 + p_front))].max() + 0.5 * (z[1] - z[0])
        # Behind the base the gas is uniform between the base and the tail of the rarefaction.
        tail = 0.03 + (w - (c - (G - 1) / 2 * w)) * t
        back = (z < base - 0.0008) & (z > max(tail, 0.03) if tail < base else True) & (z > base - 0.004)
        rows.append((p[mid].mean() / p_front - 1, (cross - 0.05) / (zs - 0.05) - 1, p[back].mean() / p_back - 1,
                     np.ptp(p[back]) / p_back))
    detail = "; ".join("ahead %+.2f%%, shock speed %+.2f%%, behind %+.2f%% (ripple %.1f%%)" % tuple(100 * v for v in r) for r in rows)
    r = rows[-1]
    check("Piston shock against the exact solution (8/16/32 cells)",
          abs(r[0]) < 0.01 and abs(r[1]) < 0.015 and abs(r[2]) < 0.05, detail)


def gap_flow(level):
    """Quarter model: mass flow over the ideal choked flow, with 2^level cells across the annulus."""
    p0, T0 = 1e6, 600.0
    ideal = np.pi * (0.0051**2 - 0.0046**2) * p0 * np.sqrt(G / R / T0) * (2 / (G + 1)) ** ((G + 1) / 2 / (G - 1))
    _, d = run(f"gap_{2**level}", amr__n_cell=[16, 16, 48], amr__max_level=level, amr__max_grid_size=16,
               amr__n_error_buf=0, amr__grid_eff=0.95, geometry__prob_lo=[0, 0, 0], geometry__prob_hi=[0.008, 0.008, 0.024],
               geometry__is_periodic=[0, 0, 0], bc__lo=["wall", "wall", "ambient"], bc__hi=["wall", "wall", "outflow"],
               gas__p_ambient=p0, gas__T_ambient=T0, init__regions="lo", init__lo__box=[-1, -1, 0.014, 1, 1, 1],
               init__lo__p=5e4, init__lo__T=300, solid__tubes="t", solid__t=[0.0051, 9, 0.011, 0.014],
               bullet__outline_s=[0, 0, 0.010, 0.010], bullet__outline_r=[0, 0.0046, 0.0046, 0],
               bullet__t=[0, 1], bullet__z=[0.005, 0.005], bullet__v=[0, 0], refine__zones="ring",
               refine__ring__cyl=[0.0056, 0.0095, 0.0155, 0.0043], refine__ring__level=level,
               run__stop_time=4e-5, run__plane_z=0.012, run__diag_int=5)
    t, flow = d["t_s"], d["plane_flow_kg_per_s"] * 4 / ideal
    return [flow[(t > a) & (t <= b)].mean() for a, b in ((2e-5, 3e-5), (3e-5, 4.1e-5))]


def test_gap():
    flows = [gap_flow(level) for level in (1, 2, 3)]
    cd = [f[1] for f in flows]
    steady = max(abs(b / a - 1) for a, b in flows)
    check("Choked 0.5 mm annulus at 2/4/8 cells, flow over ideal",
          0.6 < min(cd) and max(cd) < 1.02 and steady < 0.02 and abs(cd[1] / cd[2] - 1) < abs(cd[0] / cd[2] - 1),
          "%.4f %.4f %.4f (vs 8 cells: %+.1f%%, %+.1f%%); change over the last 10 us: " % (*cd, 100 * (cd[0] / cd[2] - 1), 100 * (cd[1] / cd[2] - 1))
          + " ".join("%+.2f%%" % (100 * (b / a - 1)) for a, b in flows))


if __name__ == "__main__":
    tests = {k[5:]: v for k, v in list(globals().items()) if k.startswith("test_")}
    for name in sys.argv[1:] or tests:
        tests[name]()
    print(f"{sum(RESULTS)}/{len(RESULTS)} passed")
    sys.exit(not all(RESULTS))
