# suppressor-sim

A 3D simulator of the gas flow through a suppressor with the **bullet in it**, and **SilentLab**, the web page that shows the results. A barrel model drives the bullet down the bore. A compressible flow solver then moves it through the blast chamber and the baffle bores, with the gas flowing around it.

Load data covers 9mm, .300 BLK, .22 LR, 5.56/.223, .45 ACP, .40 S&W and 10mm. Only 9mm 147 gr has been run in 3D so far.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Node.js 22 or newer.

**Open SilentLab:** it is a private site behind Cloudflare Access, and works on a phone too. Open a can STL and choose **Run Simulation**, or pick a run in the list on the left. See [docs/site.md](docs/site.md) for how it stores runs, and how to deploy it or try it locally.

**Get an instant estimate** (free, no 3D run):

```sh
uv sync
uv run ssim rom examples/geometry/advanced-v1 --cartridge 9mm-luger --load 147-xtp-ultimate-max
```

**Run the 3D solver** on a rented GPU: see [docs/modal.md](docs/modal.md). This costs money, and nothing stops runs at a total. `ssim spend` shows it so far.

## Results so far

9mm 147 gr subsonic, 16 in barrel, dB quieter than a bare muzzle:

| Can | Bullet | Exit | 300 mm to the side | Push on the bolt |
|---|---|---|---|---|
| `advanced-v1` (flow-through) | yes | 10.7 | 17.9 | 1.10x |
| | no | 15.4 | 18.4 | 1.08x |
| `traditional` | yes | 15.4 | 23.1 | 1.52x |
| | no | 19.3 | 22.6 | 1.53x |

These runs have no wall friction, wall heat or bullet spin. The solver has all three now, but no can has been run with them yet. Don't compare new runs with these.

## What to trust

Nothing here has been checked against a measured suppressor. Absolute dB, pressures and temperatures are uncertain. **Comparisons between cans run with the same settings are the useful output.** The checks that were done, and the known limits, are in [solver/RESULTS.md](solver/RESULTS.md).

## How it fits together

1. **Geometry** (`src/ssim/geometry/`) checks a can STL or STEP file, adds the mount and the barrel, and works out where the muzzle sits.
2. **Barrel model** (`src/ssim/ballistics/`) turns a load into the gas state in the bore and the bullet's motion.
3. **Solver** (`solver/`, C++ on AMReX) runs the 3D flow, on the Mac's CPU or an NVIDIA GPU.
4. **Post-processing** (`src/ssim/acoustics/`, `src/ssim/thermal/`) works out sound at 1 m and at the ear, heat over a string of shots, and a strength screen for printed plastics.
5. **Results** (`src/ssim/results/`) packs a can run and its bare-muzzle run into one `.ssim` file.
6. **SilentLab** (`app/`) shows that file. Its site (`site/`) starts runs and keeps their files and history.

`uv run ssim --help` lists every command.

## Layout

| Path | Contents |
|---|---|
| `app/` | SilentLab, the results viewer (React, Vite, Three.js) |
| `site/` | The Cloudflare Worker behind SilentLab: sign-in, run history, files and meter readings |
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

- **Finished runs are not in this repo.** The site deletes a file 14 days after it was last opened, so download the ones to keep. Runs from the command line, and all runs before the site, are in `~/SilentLab/runs` and nowhere else.
