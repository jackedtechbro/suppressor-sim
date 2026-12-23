# suppressor-sim

A standalone 3D simulator of the gas flow through a suppressor with the **bullet in it**. A barrel model drives the bullet down the bore. A compressible flow solver then moves it through the blast chamber and the baffle bores, with the gas flowing around it.

It is built for any caliber. 9mm comes first, then .300 BLK, .22 LR, 5.56/.223, .45 ACP, .40 S&W and 10mm.

**Status:** scaffold only. The barrel model and the solver aren't written yet.

## How it fits together

1. **Barrel model** (Python, `src/ssim/ballistics/`) turns a cartridge file and a powder file into a hand-off: the gas state in the bore and the bullet's motion.
2. **Solver** (C++ on AMReX, `solver/`) takes the hand-off and the can geometry and runs the 3D flow.
3. **CLI and job runner** (Python, `src/ssim/`) tie the two together, locally now and on rented NVIDIA GPUs later.

See [docs/architecture.md](docs/architecture.md) for the design and [docs/handoff.md](docs/handoff.md) for the interface between the barrel model and the solver.

## Setup

You need [uv](https://docs.astral.sh/uv/). The solver also needs CMake 3.25 or newer and a C++ compiler.

```sh
uv sync
uv run ssim --help
```

`solver/` is a CMake skeleton that pins AMReX 26.12. It has no targets of its own yet and hasn't been configured or built.

## Layout

| Path | Contents |
|---|---|
| `src/ssim/` | CLI, `ballistics/` (barrel model), `jobs/` (job runner) |
| `data/cartridges/`, `data/powders/` | One YAML file per cartridge and per powder |
| `solver/` | CMake project, `src/`, `cases/`, `tests/` |
| `examples/geometry/` | Three 9mm geometries: `bare`, `traditional`, `advanced-final` |
| `reference/openfoam-kit/` | Reference results from earlier OpenFOAM runs without a bullet |
| `docs/` | Architecture and the hand-off contract |

## What to trust

There are no measurements behind this yet. Treat absolute pressures and temperatures as uncertain. Comparisons between cans are the useful output.
