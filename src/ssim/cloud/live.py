"""The gas flow of a run that is still going, one small file per saved 3D frame, so an app can draw it before there is a results file.

A process of its own makes them beside the solver at the lowest priority, so nothing that goes wrong here reaches the run.
The service reads them too and has no numpy, so only `make` may import more than the standard library.
"""

import json
import os
import shutil
import struct
import subprocess
import sys
import time
import traceback
from pathlib import Path

# In a run's folder, beside out/, so whatever deletes the run's raw output deletes these.
FOLDER, INDEX, PART = "live", "index.json", ".part"
FORMAT = 1
LOOK_S = 2
# What write_field in solver/src/Output.cpp puts before the values.
HEAD = struct.Struct("<2d3i4f4f")


def file(case: Path, n: int | None = None) -> Path:
    """One frame, or the index without a number"""
    return case / FOLDER / (INDEX if n is None else f"{n:05d}.json")


def index(case: Path) -> dict | None:
    path = file(case)
    return json.loads(path.read_text()) if path.exists() else None


def span(case: Path) -> dict | None:
    """What GET /library says of them: how many there are and the last one's time"""
    try:
        told = index(case)
        return {"count": len(told["frames"]), "to_ms": told["frames"][-1]["t_ms"]} if told else None
    except (OSError, ValueError, KeyError, IndexError):
        # The history must open whatever happened to these.
        return None


def _write(path: Path, text: str) -> None:
    part = path.with_name(path.name + PART)
    part.write_text(text)
    part.replace(path)


# --- beside the solver ------------------------------------------------------------------------------------------------

def start(scratch: Path) -> subprocess.Popen:
    env = os.environ | {"PYTHONPATH": os.pathsep.join(filter(None, [str(Path(__file__).resolve().parents[2]), os.environ.get("PYTHONPATH")])),
                        "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    return subprocess.Popen([sys.executable, "-P", "-m", "ssim.cloud.live", str(scratch)], cwd=scratch, env=env, stdin=subprocess.DEVNULL)


def save(scratch: Path, case: Path) -> bool:
    """Copy new frames to the volume and say whether there were any. Never raises."""
    try:
        told, kept = index(scratch), index(case)
        if told is None or (kept and len(kept["frames"]) >= len(told["frames"])):
            return False
        file(case).parent.mkdir(exist_ok=True)
        for n in {f["n"] for f in told["frames"]} - {f["n"] for f in (kept or {"frames": []})["frames"]}:
            to = file(case, n)
            shutil.copyfile(file(scratch, n), to.with_name(to.name + PART))
            to.with_name(to.name + PART).replace(to)
        # Last, so it never names a frame that isn't there.
        _write(file(case), json.dumps(told))
        return True
    except Exception:
        traceback.print_exc()
        return False


def _heads(out: Path, known: dict) -> dict[int, tuple[float, float]]:
    """Solver time in s and z of the bullet's base in m for each field file that is whole, by number"""
    for path in out.glob("field_*.bin"):
        n = int(path.stem.split("_")[1])
        if n in known:
            continue
        with open(path, "rb") as f:
            head = f.read(HEAD.size)
        if len(head) == HEAD.size:
            t, base, nx, ny, nz, *_ = HEAD.unpack(head)
            # The solver writes straight to the final name.
            if path.stat().st_size == HEAD.size + 8 * nx * ny * nz:
                known[n] = (t, base)
    return dict(sorted(known.items()))


def _left_barrel(heads: dict[int, tuple[float, float]], muzzle: float) -> float | None:
    """Solver time when the bullet's base passes the muzzle, or None before a frame shows that it has"""
    all_ = list(heads.values())
    for (t0, z0), (t1, z1) in zip(all_, all_[1:]):
        if z0 < muzzle <= z1:
            return t0 + (t1 - t0) * (muzzle - z0) / (z1 - z0)
    return None


def make(case: Path, wait=time.sleep) -> None:
    """Turn each 3D field in out/ into a frame as it appears, up to the last one a results file would have.

    Frames go by the solver's own number, which a resumed run goes on counting, so none is made twice. Their clock starts when the
    bullet leaves the barrel, so there are none until it has.
    """
    import numpy as np

    from ssim.results import flow
    from ssim.results.run import Run, read_field

    run, told, known = Run(case, has_results=False), index(case), {}
    if run.mode != "bullet" or (told and told["format"] != FORMAT):
        return
    file(case).parent.mkdir(exist_ok=True)
    can = flow.triangles(run.can_stl) if run.can_stl else None
    radius = float(np.hypot(can[..., 0], can[..., 1]).max()) / 1e3 if can is not None else None
    mm = lambda z: round((z + run.shift) * 1e3, 3)  # noqa: E731
    while True:
        known = _heads(case / "out", known)
        left = told["exit_ms"] / 1e3 if told else _left_barrel(known, run.muzzle)
        for n, (t, base) in known.items() if left is not None else ():
            if told and any(f["n"] == n for f in told["frames"]):
                continue
            if any((t0 - left) * 1e3 >= flow.VOLUME_END_MS for m, (t0, _) in known.items() if m < n):
                return
            corner, h, values = read_field(case / f"out/field_{n:05d}.bin")
            box, speeds = flow.velocity(run, corner, h, values, radius)
            top = flow.top_speed([speeds])
            cut = flow.pressure_section({"t": np.array([t - left]), "x0": corner[0] + h / 2, "z0": corner[2] + h / 2, "h": h,
                                         "p": flow.on_cut(values)[None] - run.ambient_Pa}, run.shift)
            at = {"n": n, "t_ms": round((t - left) * 1e3, 3) + 0.0, "bullet_mm": mm(base)}
            _write(file(case, n), json.dumps(at | {"max": top, "u": flow.coded_speed(speeds, top), "p": cut["p"]}))
            told = told or {"format": FORMAT, "exit_ms": left * 1e3, "vol": box, "sec": {k: cut[k] for k in ("nx", "nz", "x0", "z0", "h")},
                            "muzzle_mm": mm(run.muzzle), "front_mm": mm(run.exit_z), "shift_mm": mm(0), "twist_mm": run.twist_mm, "frames": []}
            told["frames"] = sorted([*told["frames"], at], key=lambda f: f["n"])
            _write(file(case), json.dumps(told))
        wait(LOOK_S)


if __name__ == "__main__":
    os.nice(19)
    make(Path(sys.argv[1]))
