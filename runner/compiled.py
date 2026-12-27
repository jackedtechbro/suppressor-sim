"""Fetches the compiled GPU solver from the image runs already use, into runner/build/COMMIT.

    uv run modal run runner/compiled.py

It starts one small CPU container on your Modal account. Modal builds the image first if this solver version has never run.
"""

import json
import subprocess
from pathlib import Path

import modal

from ssim.cloud.app import _image, solver_commit

app = modal.App("ssim-compiled", image=_image() if modal.is_local() else None)


@app.function(cpu=1, memory=1024, timeout=600)
def files() -> dict[str, bytes]:
    from ssim.cloud.remote import binary

    solver = Path("/tmp/ssim_solver")
    subprocess.run(["strip", "-o", str(solver), str(binary(True))], check=True)
    linked = subprocess.run(["ldd", str(solver)], capture_output=True, text=True, check=True).stdout
    print(linked)
    libraries = [Path(line.split("=>")[1].split()[0]) for line in linked.splitlines() if "=>" in line and "/cuda" in line]
    return {p.name: p.read_bytes() for p in (solver, *libraries)}


@app.local_entrypoint()
def main():
    commit = solver_commit()
    out = Path(__file__).parent / "build" / commit
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files.remote().items():
        (out / name).write_bytes(data)
        print(f"{name}: {len(data) / 1e6:.1f} MB")
    (out / "solver.json").write_text(json.dumps({"commit": commit}))
