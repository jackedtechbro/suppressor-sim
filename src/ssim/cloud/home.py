"""The Modal app for a person's own account: the run service and the solver, with their history on a volume of their own.

runner/ puts it in a download with the compiled solver. Nothing here needs this repository.
"""

import json
import os
from pathlib import Path

import modal

from ssim.cloud import remote, site
from ssim.cloud.machines import MEMORY_GIB
from ssim.cloud.service import SOLVER_APP, api, ended, launch, stop

# The app, its volume and its secret all have this name.
NAME = "gcbench-simulate"
KEY, ABOUT = "GCBENCH_SIMULATE_KEY", "GCBENCH_SIMULATE_ABOUT"
# In the download: solver/, data/ and about.json sit beside the package.
PAYLOAD = Path(__file__).resolve().parents[2]
PACKAGES = ("numpy==2.5.5", "scipy==1.18.1", "trimesh==5.2.6", "manifold3d==4.0.0", "networkx==3.7", "pyyaml==6.0.5")


def about() -> dict:
    """Which version this is, for apps to check"""
    return json.loads(os.environ.get(ABOUT) or (PAYLOAD / "about.json").read_text())


def _images():
    settings = {"SSIM_VOLUME": NAME, SOLVER_APP: NAME, ABOUT: json.dumps(about())}
    small = modal.Image.debian_slim(python_version="3.12").pip_install("starlette==1.11.2").env(settings)
    # The solver was built on this Ubuntu, so it needs a C library at least as new.
    full = (modal.Image.from_registry("ubuntu:24.04", add_python="3.12").apt_install("libstdc++6", "libgomp1").pip_install(*PACKAGES)
            .env(settings | {"LD_LIBRARY_PATH": str(remote.binary(True).parent)})
            .add_local_dir(PAYLOAD / "solver/bin", str(remote.binary(True).parent), copy=True).run_commands(f"chmod +x {remote.binary(True)}")
            .add_local_dir(PAYLOAD / "solver/tools", "/solver/tools").add_local_dir(PAYLOAD / "data", "/data"))
    return small.add_local_python_source("ssim"), full.add_local_python_source("ssim")


# A checkout has no compiled solver to install, but its tests import this.
_small, _full = _images() if modal.is_local() and (PAYLOAD / "about.json").exists() else (None, None)
app = modal.App(NAME)
_common = {"volumes": {str(remote.VOLUME): modal.Volume.from_name(NAME, create_if_missing=True, version=2)}}


@app.function(image=_full, memory=MEMORY_GIB * 1024, timeout=3600, scaledown_window=2, **_common)
def solve(run_id: str, gpu: bool, wall_limit_s: float, extra: list[str]) -> dict:
    return remote.solve(run_id, gpu, wall_limit_s, extra)


# One at a time, so two runs of the same shot don't each start a bare run.
@app.function(image=_full, max_containers=1, cpu=2, memory=4096, timeout=1200, scaledown_window=2, **_common)
def prepare(run_id: str, setup: dict) -> None:
    remote._volume().reload()
    site.begin(run_id, setup, about()["solver"], launch)


@app.function(image=_small, secrets=[modal.Secret.from_name(NAME)], max_containers=1, scaledown_window=60, **_common)
@modal.concurrent(max_inputs=20)
@modal.asgi_app()
def web():
    return api(remote._volume(), os.environ.get(KEY, ""), prepare.spawn, launch, ended, stop, about())
