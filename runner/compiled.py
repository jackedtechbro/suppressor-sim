"""Builds the GPU solver for the download on Modal, from the last commit that changed it, into runner/build/COMMIT.

    uv run modal run runner/compiled.py

It uses your Modal account's CPUs for about a quarter of an hour, once for each solver version.
"""

import json
import subprocess
from pathlib import Path

import modal

from ssim.cloud.app import _committed_solver, solver_commit

BUILD = "/repo/solver/build-cuda"
# "real" leaves out PTX, readable code that only GPUs newer than these would need.
CUDA = "-DAMReX_GPU_BACKEND=CUDA '-DCMAKE_CUDA_ARCHITECTURES=80-real;90-real'"


def _image() -> modal.Image:
    solver = _committed_solver()
    stubs = " ".join(f"solver/src/{f.name}" for f in sorted((solver / "src").glob("*.cpp")))
    return (modal.Image.from_registry("nvidia/cuda:12.8.1-devel-ubuntu24.04", add_python="3.12").entrypoint([])
            .apt_install("git", "g++", "make").pip_install("cmake>=3.28,<4").workdir("/repo")
            .add_local_file(solver / "CMakeLists.txt", "/repo/solver/CMakeLists.txt", copy=True)
            .run_commands(f"mkdir -p solver/src && touch {stubs}", f"cmake -S solver -B {BUILD} {CUDA} && cmake --build {BUILD} -j 16 --target amrex_3d")
            .add_local_dir(solver / "src", "/repo/solver/src", copy=True).run_commands(f"cmake --build {BUILD} -j 16")
            .add_local_python_source("ssim"))


app = modal.App("ssim-compiled", image=_image() if modal.is_local() else None)


@app.function(cpu=1, memory=1024, timeout=600)
def files() -> dict[str, bytes]:
    solver = Path("/tmp/ssim_solver")
    subprocess.run(["strip", "-o", str(solver), f"{BUILD}/ssim_solver"], check=True)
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
