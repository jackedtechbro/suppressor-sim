"""Hash the output of three short cases, to show that a refactor changed nothing: uv run python fingerprint.py <solver binary>"""
import hashlib
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "solver/tools")]
from slices import read_slice  # noqa: E402
from ssim.geometry import plain  # noqa: E402

TMP = tempfile.TemporaryDirectory()
G = TMP.name
for name in ("plain", None):
    plain.prepared(Path(G) / (name or "bare"), name)
BOX = ["geometry.coord_sys=0", "geometry.is_periodic=0 0 0", "amr.v=0", "amrex.v=0", "run.slice_dt=1", "run.diag_int=5"]
CASES = {
    # An STL can, four levels, turbulence, 3D output.
    "can": BOX + ["amr.n_cell=16 16 32", "amr.max_level=2", "amr.blocking_factor=8", "geometry.prob_lo=-0.032 -0.032 0.03",
                  "geometry.prob_hi=0.032 0.032 0.158", f"solid.stl={G}/plain/barrel.stl {G}/plain/can.stl",
                  "refine.zones=a b", "refine.a.cyl=0.027 0 0.2", "refine.a.level=1", "refine.b.cyl=0.012 0.05 0.1", "refine.b.level=2",
                  "init.regions=g", "init.g.cyl=0.0056 0 0.06", "init.g.p=3e6", "init.g.T=900", "init.g.w=300", "init.g.Y=1", "turb.model=ke",
                  "probe.names=p q", "probe.p=1e-4 1e-4 0.08", "probe.q=0.012 1e-4 0.1", "field.box=-0.02 -0.02 0.05 0.02 0.02 0.1",
                  "run.max_step=60", "run.stop_time=1"],
    # The hand-off, two gases and the bullet leaving the muzzle.
    "bullet": BOX + ["amr.n_cell=16 16 48", "amr.max_level=2", "amr.blocking_factor=8", "geometry.prob_lo=-0.032 -0.032 -0.12",
                     "geometry.prob_hi=0.032 0.032 0.072", f"solid.stl={G}/bare/barrel.stl", "refine.zones=a", "refine.a.cyl=0.0053 -1 0.05",
                     "refine.a.level=2", "bullet.handoff=data/handoffs/9mm-luger-16in/147-xtp-ultimate-max-50mm/handoff.json",
                     "bullet.muzzle_z=0.0127", "turb.model=ke", "probe.names=p", "probe.p=1e-4 1e-4 0.03", "run.max_step=700", "run.stop_time=1"],
    # Closed box, no turbulence, symmetric redistribution.
    "sphere": BOX + ["amr.n_cell=32 32 32", "amr.max_level=0", "geometry.prob_lo=-0.1 -0.1 -0.1", "geometry.prob_hi=0.1 0.1 0.1",
                     "bc.lo=wall wall wall", "bc.hi=wall wall wall", "solid.spheres=s", "solid.s=0 0 0.03 0.025", "init.regions=b",
                     "init.b.sphere=0 0 -0.04 0.02", "init.b.p=2e6", "init.b.T=1500", "probe.names=p", "probe.p=0.0401 1e-4 0.03",
                     "run.scheme=rk2", "run.max_step=80", "run.stop_time=1"],
}


def contents(path):
    if not path.name.startswith("slice_"):
        return path.read_bytes()
    # Only the values every version writes, so builds from before and after a new one can be compared.
    t, base, boxes = read_slice(path)
    return b"".join([t.tobytes(), base.tobytes(), *(b[k].tobytes() for b in boxes for k in ("V", "p", "T", "rho", "u", "w", "Y"))])


def fingerprint(item):
    name, args = item
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([Path(sys.argv[1]).resolve(), *args, f"run.out={tmp}"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode:
            return f"{name}: " + (r.stdout + r.stderr)[-900:]
        # diag.csv holds sums whose last digits depend on the thread count, so it isn't hashed.
        files = sorted(f for f in Path(tmp).iterdir() if f.suffix == ".bin" or f.name == "probes.csv")
        h = hashlib.sha256(b"".join(map(contents, files))).hexdigest()[:16]
        return f"{name} {len(files)} files {h} " + (Path(tmp) / "probes.csv").read_text().splitlines()[-1][:70]


with ThreadPoolExecutor(3) as pool:
    print(*pool.map(fingerprint, CASES.items()), sep="\n")
