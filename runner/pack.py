"""Makes the download: a wheel with the installer, the compiled solver and only the Python a run needs.

    uv run python runner/pack.py BIN     BIN is the folder runner/compiled.py fills

The C++ source, the instant estimate (Bad Idea Labs code) and NVIDIA's developer kit stay out.
"""

import ast
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = ROOT / "src"
VERSION = "1.0.0"
# Pinned: the installer uses Modal's sign-in, which has no public Python call.
MODAL = "modal==1.7.1"
ENTRY = "ssim.cloud.home"
# STEP files need a 200 MB kernel, and the app only sends STLs.
LEFT_OUT = {"ssim.geometry.step"}
FORBIDDEN = ("ssim.rom", "ssim.cloud.app", "ssim.cloud.spend", "ssim.cloud.web")
# What NVIDIA's CUDA license, Attachment A, lets an application bring along.
NVIDIA = ("libcudart.so", "libcurand.so")
OURS = ("ssim_solver", "solver.json")


def _file(module: str) -> Path | None:
    base = SRC / module.replace(".", "/")
    return next((p for p in (base.with_suffix(".py"), base / "__init__.py") if p.exists()), None)


def modules(entry: str = ENTRY) -> dict[str, Path]:
    """Every module of ours a run can reach, wherever in the code it is imported"""
    found, todo = {}, [entry]
    while todo:
        module = todo.pop()
        path = _file(module)
        if path is None or module in found or module in LEFT_OUT:
            continue
        found[module] = path
        todo += [module.rsplit(".", 1)[0]] if "." in module else []
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module:
                todo += [node.module, *(f"{node.module}.{a.name}" for a in node.names)]
            elif isinstance(node, ast.Import):
                todo += [a.name for a in node.names]
    return found


def stage(compiled: Path, out: Path) -> Path:
    """Lays the package out in `out`"""
    package = out / "src/gcbench_simulate"
    payload = package / "payload"
    shutil.copytree(HERE / "gcbench_simulate", package, ignore=shutil.ignore_patterns("__pycache__"))
    found = modules()
    bad = [m for m in found if m.startswith(FORBIDDEN)]
    if bad:
        raise SystemExit(f"these must not be in the download: {', '.join(bad)}")
    for path in found.values():
        _copy(path, payload / path.relative_to(SRC))
    _copy(SRC / "ssim/thermal/materials.yaml", payload / "ssim/thermal/materials.yaml")
    shutil.copytree(ROOT / "data", payload / "data", ignore=shutil.ignore_patterns("handoffs", ".DS_Store"))
    _copy(ROOT / "solver/tools/make_case.py", payload / "solver/tools/make_case.py")
    for path in sorted(compiled.iterdir()):
        if path.name not in OURS and not path.name.startswith(NVIDIA):
            raise SystemExit(f"{path.name} isn't on the list of files the download may contain")
        if path.name != "solver.json":
            _copy(path, payload / "solver/bin" / path.name)
    contract = json.loads((ROOT / "contract/version.json").read_text())["contract"]
    solver = json.loads((compiled / "solver.json").read_text())["commit"]
    (payload / "about.json").write_text(json.dumps({"contract": contract, "runner": VERSION, "solver": solver}))
    shutil.copytree(HERE / "licenses", out / "licenses")
    shutil.copy(HERE / "README.md", out / "README.md")
    (out / "pyproject.toml").write_text(f'''[project]
name = "gcbench-simulate"
version = "{VERSION}"
description = "Sets up GunCAD Bench's suppressor simulator in your own Modal account"
readme = "README.md"
license-files = ["licenses/*"]
requires-python = ">=3.11,<3.15"
dependencies = ["{MODAL}"]

[project.scripts]
gcbench-simulate = "gcbench_simulate.__main__:main"

[build-system]
requires = ["uv_build>=0.10.0,<0.15"]
build-backend = "uv_build"
''')
    return out


def _copy(path: Path, to: Path) -> None:
    to.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, to)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    with tempfile.TemporaryDirectory() as temporary:
        folder = stage(Path(sys.argv[1]), Path(temporary) / "gcbench-simulate")
        subprocess.run(["uv", "build", "--wheel", "--out-dir", str(HERE / "dist"), str(folder)], check=True)


if __name__ == "__main__":
    main()
