# suppressor-sim

A 3D simulator of the gas flow through a suppressor with the **bullet in it**. A barrel model drives the bullet down the bore. A compressible flow solver then moves it through the blast chamber and the baffle bores, with the gas flowing around it.

This repo is the solver only. **GunCAD Bench** is where runs are set up, started and looked at, under Simulate (`guncad-workbench`, `docs/simulate.md`).

Load data covers 9mm, .300 BLK, .22 LR, 5.56/.223, .45 ACP, .40 S&W and 10mm. Only 9mm 147 gr has been run in 3D so far.

## Quick start

You need [uv](https://docs.astral.sh/uv/), and Node.js 22 or newer for the instant estimate.

**Use it from GunCAD Bench:** it installs this solver in your own Modal account, with the download [runner/pack.py](runner/pack.py) makes.

**Get an instant estimate** (free, no 3D run):

```sh
uv sync
uv run ssim rom examples/geometry/advanced-v1 --cartridge 9mm-luger --load 147-xtp-ultimate-max
```

**Run the 3D solver** on a rented GPU: see [docs/modal.md](docs/modal.md). This costs money, and nothing stops runs at a total. `ssim spend` shows it so far.

## Results so far

9mm 147 gr subsonic, 16 in barrel. The dB columns say how much lower the simulated **peak pressure** is than from a bare muzzle: the mean around the exit at 150 and 300 mm, and 300 mm beside the muzzle. They aren't sound-meter readings and can't be compared with SAAMI Z299.6 or published figures.

| Can | Bullet | Exit | 300 mm to the side | Push on the bolt |
|---|---|---|---|---|
| **`advanced-v1` (flow-through)** | **yes, current solver** | **9.2** | **17.3** | **1.02x** |
| | yes, no friction, heat or spin | 10.7 | 17.9 | 1.10x |
| | no | 15.4 | 18.4 | 1.08x |
| **`traditional`** | **yes, current solver** | **15.3** | **24.3** | **1.34x** |
| | yes, no friction, heat or spin | 15.4 | 23.1 | 1.52x |
| | no | 19.3 | 22.6 | 1.53x |

The current rows are from December 27 (solver version 2, `bare-r1`, `traditional-r1` and `advanced-v1-r1`). Only compare rows of the same kind:

- **Push** is the bolt-face impulse over the whole run, about 7.4 ms. For `traditional` it was still rising at the end (1.24x after 5 ms in the current run), so its final figure is higher.
- **The rows without a bullet** start from an estimated muzzle state, with one ideal gas standing in for both propellant gas and air.
- **The older rows with a bullet** started with 3% more propellant gas than the barrel model gives, because their barrel had no chamber and a slightly wide bore.

## What to trust

Nothing here has been checked against a measured suppressor. Absolute dB, pressures and temperatures are uncertain. **Comparisons between cans run with the same settings are the useful output.** The checks that were done, and the known limits, are in [solver/RESULTS.md](solver/RESULTS.md).

## How it fits together

1. **Geometry** (`src/ssim/geometry/`) checks a can STL or STEP file, adds the mount and the barrel, and works out where the muzzle sits.
2. **Barrel model** (`src/ssim/ballistics/`) turns a load into the gas state in the bore and the bullet's motion.
3. **Solver** (`solver/`, C++ on AMReX) runs the 3D flow on a rented NVIDIA GPU. It also builds for a CPU.
4. **Post-processing** (`src/ssim/acoustics/`, `src/ssim/thermal/`) works out sound at 1 m and at the ear, heat over a string of shots, and a strength screen for printed plastics.
5. **Results** (`src/ssim/results/`) packs a can run and its bare-muzzle run into one `.gcsim` file.
6. **Service** (`src/ssim/cloud/`) runs all of that on Modal, and gives GunCAD Bench the runs and their files.

`uv run ssim --help` lists every command.

## Layout

| Path | Contents |
|---|---|
| `src/ssim/` | The `ssim` command and everything in Python |
| `runner/` | The download that sets the solver up in someone's own Modal account, for GunCAD Bench ([how to make it](runner/pack.py)) |
| `contract/` | What GunCAD Bench needs to know about the solver and its files |
| `solver/` | The 3D solver, its tests and [results](solver/RESULTS.md) |
| `rom/` | Source of the instant estimate |
| `data/` | Cartridges, powders, threads, mounts and hand-offs |
| `examples/geometry/` | `bare`, `traditional`, `advanced-v1` and the older `advanced-final` |
| `reference/` | Published jet data and earlier OpenFOAM results |
| `docs/` | One page per part, plus the two below |

- [docs/report/report.md](docs/report/report.md): the shareable report on the method and findings
- [docs/plan/plan.md](docs/plan/plan.md): the project plan, with the research behind it

## Keep in mind

- **Finished runs are not in this repo.** Runs from GunCAD Bench are in the Modal account they ran in. Runs from the command line are in `~/SilentLab/runs`; runs from the old SilentLab site are in `~/SilentLab/from-the-site`. Neither has another copy.
