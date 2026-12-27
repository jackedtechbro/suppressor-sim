# suppressor-sim

**An open-source 3D gas-flow (CFD) solver for firearm suppressors, with the moving bullet in the simulation.** It is written in C++ on AMReX and runs on NVIDIA GPUs.

![Cutaway of a baffled suppressor with hot gas filling the chambers and the bullet just past the front cap](docs/images/hero.png)

*Gas temperature, 0.6 ms after the bullet leaves the barrel. Dark is outside air, lighter is hotter.*

Give it a can as an STL or STEP file and a cartridge load. It works out the gas flow from the last 50 mm of barrel until the can has mostly emptied. From that it gets:

- **Blast:** pressure at points around the can, and sound carried out to 1 m and the shooter's ear
- **Backpressure:** the push on the bolt face
- **Inside the can:** pressure, temperature and flow in every chamber
- **The can itself:** heat over a string of shots, and a strength screen for printed plastics

Each can is compared with a bare muzzle, using the same load and barrel.

This repo is the solver only. Runs are set up, started and viewed in **GunCAD Bench**, under Simulate.

**On this page:** [One shot](#one-shot) · [How it works](#how-it-works) · [The hard parts](#the-hard-parts) · [Why AMReX](#why-amrex) · [What to trust](#what-to-trust) · [Quick start](#quick-start) · [Layout](#layout)

## One shot

![Animation of the bullet crossing the can, followed by hot gas](docs/images/shot.gif)

The bullet crosses this can in about half a millisecond. The gas keeps leaving for several more.

![Four moments of the shot, from the bullet in the barrel to the can emptying](docs/images/steps.png)

### Following the gas

![Animation of propellant gas and air particles moving through the can](docs/images/particles.gif)

Orange is propellant gas from the barrel, blue is the air that was in the can. The gas shoots down the bore, and each baffle peels some off into a swirl that traps it.

![Streamlines through a baffled can and a flow-through can, coloured by speed](docs/images/streamlines.png)

Streamlines show which way the gas is heading at one instant. The fast jet stays in the bore while the chambers turn slowly beside it.

*Both are traced from the solver's saved velocities on the flat cut, so they leave out movement across it. That matters more in the flow-through can, whose passages aren't the same all the way round. The particles follow the average flow, without the small-scale mixing the turbulence model adds, and how many are drawn says nothing about density.*

### One moment, four ways

The solver stores the full state of the gas, so one moment can be looked at in several ways:

![The same moment as pressure, temperature, Mach number and density change](docs/images/fields.png)

The pressure picture shows how each chamber is loaded. Mach number shows where the jet down the bore is still supersonic. The schlieren view brings out shocks and mixing, much like the optical method of the same name.

Outside the can, the same view shows the blast wave spreading:

![Blast outside a bare muzzle, a baffled can and a flow-through can](docs/images/blast.png)

*Each panel is at its own time after the bullet leaves the barrel, so compare the shapes, not how far the waves have travelled.*

All pictures here are simulated: 9mm 147 gr subsonic from a 16 in barrel, on a flat cut through the bore. [docs/images/draw.py](docs/images/draw.py) draws them from the run files.

## How it works

```mermaid
flowchart LR
    L["Cartridge and powder"] --> B["Barrel model"]
    C["Can STL or STEP"] --> G["Geometry check,<br/>mount and barrel added"]
    B --> H["Gas state and<br/>bullet motion"]
    H --> S["3D flow solver<br/>on a GPU"]
    G --> S
    S --> P["Sound, heat<br/>and strength"]
    P --> R["One .gcsim file"]
    S --> R
```

1. **The barrel model burns the powder.** It is a fast calculation, fitted to published velocity and pressure data. It covers the shot from ignition until the bullet's base is 50 mm from the muzzle.
2. **The 3D solver takes over.** It starts from the barrel model's gas and bullet speed. In the barrel the bullet follows the barrel model's path. Once it is out, the gas pushes it.
3. **The grid follows the detail.** Space is divided into cubes, and each step works out the mass, momentum and energy passing between neighbours. Cells are 1 mm in the can, 0.25 mm in the baffle bores while the bullet passes, and much larger in the open air.
4. **Post-processing turns the flow into answers.** Pressure and velocity recorded on a surface around the can give the sound farther away. Heat into the walls gives the can's temperature over a string of shots.

![The grid around the can, and a close-up of the bullet in a baffle bore](docs/images/mesh.png)

*The solver's own grid. On the right: 1 mm, 0.5 mm and 0.25 mm cells around the bullet as it passes a baffle.*

<details>
<summary><b>The physics, for CFD readers</b></summary>

| Part | Method |
|---|---|
| Equations | 3D compressible flow, finite volume, 64-bit |
| Shocks | HLLC flux with MUSCL-Hancock; drops to first order where the gas approaches vacuum |
| Gas | Noble-Abel propellant gas mixed with ideal-gas air |
| Jet mixing | k-epsilon with Sarkar's compressibility and Abdol-Hamid's hot-jet corrections |
| Walls and bullet | Conservative cut cells, with state redistribution for small cells |
| Friction and heat | Smooth-wall laws from Spalding, van Driest and Kader; walls stay at a set temperature |
| Rifling | Bullet spin, plus an estimated drag on the gas. The grooves are too shallow for the grid |
| Far sound | Ffowcs Williams-Hawkings |
| Barrel | Lumped model after the US Army's IBHVG2 |

Details are in [solver/README.md](solver/README.md), and sources in [THIRD_PARTY.md](THIRD_PARTY.md).
</details>

## The hard parts

**The bullet moves through a fixed grid.** If cells simply switch between solid and gas, gas appears or vanishes at every switch and makes false pressure spikes. Here each cell keeps track of how much of it is open. The open part changes smoothly, and the gas the bullet pushes aside is accounted for.

![A moving bullet base drawn as stair steps and as cut cells](docs/report/fig-moving-cells.svg)

**The gap is tiny.** In the can pictured, about 0.6 mm separates the bullet from each baffle bore. That gap sets how much gas gets ahead of the bullet, so its area has to be right even though it is only two or three cells wide.

![The gap between bullet and bore at 0.25 mm cells](docs/report/fig-gap-cells.svg)

**The gas ranges from barrel pressure to near vacuum.** Behind the jet's shocks, density can fall so low that ordinary schemes give negative pressure. The solver switches to a more careful scheme in those cells.

**Mixing decides how loud the can is.** With no turbulence model, the jet's mixing depended on cell size and so did the blast figures, both in OpenFOAM and in our own solver. That is why this one has a turbulence model, tested against published jet measurements.

## Why AMReX

[AMReX](https://github.com/AMReX-Codes/amrex) is an open-source C++ framework for grids that are fine only where needed. **It is not a ready-made CFD program**, and that is the point: no open code we found could slide a bullet through a baffle bore while conserving the gas, so that part had to be written either way.

| AMReX provides | We wrote |
|---|---|
| Grid blocks at many cell sizes, and the exchange between them | The flow solver, gas model and turbulence model |
| The same C++ on a CPU or an NVIDIA GPU | Cut cells for the can and the moving bullet |
| Memory and parallel work | Wall friction, heat, spin and rifling drag |
| A permissive licence (BSD-3) | The barrel model, recording and post-processing |

AMReX has cut cells too, but builds them once, at the start of a run. Ours have to change on every step.

### Why not OpenFOAM

OpenFOAM is where this project started. Our first runs used `rhoCentralFoam` without a bullet, and we kept them as a cross-check. It is a proven, general tool. The trouble was this one job:

- **Its shock solver and its best-suited moving mesh don't go together.** Overset meshes, where a bullet carries its own grid, are the natural fit. The compressible solver that supports them, `overRhoPimpleDyMFoam`, is pressure-based. `rhoCentralFoam` is the density-based one made for shocks, and it isn't on the overset list.
- **The other route is awkward here.** `rhoCentralFoam` does support moving meshes, and there is a tutorial with a piston in a tube. A bullet passing a row of baffles would need cells added, removed and slid past each other at every bore. We found no documented case like it.
- **We saw no useful GPU path.** The add-ons we looked at speed up the pressure solve, which `rhoCentralFoam` doesn't have.

For flow through a can without a bullet, OpenFOAM is still a reasonable choice.

### The other options

| Option | Why not |
|---|---|
| **MFC** | Fast on GPUs and has moving bodies, but its ghost-cell method doesn't conserve gas at a moving wall by itself. It now has a correction, published for a 2D body at Mach 0.3. A fix at the source is [still open](https://github.com/MFlowCode/MFC/issues/1636) |
| **blastFoam** | Built for blasts, on top of OpenFOAM. Its moving mesh stretches, which doesn't suit a body crossing narrow gaps. No GPU |
| **PeleC** | Also built on AMReX, with cut cells, but its walls don't move |
| **JAX-Fluids, PyFR** | GPU research codes. Our case would have needed much of the same new work |
| **WaterLily, Trixi** (Julia) | WaterLily has moving bodies but only incompressible flow. Trixi has compressible flow but no cut cells on a GPU |
| **STAR-CCM+, Fluent, CONVERGE** | Can do this. Licences are by quote, none runs on macOS, and we couldn't change or share the code |
| **ONERA CEDRE** | Closest published work, on a 40 mm gun. Not available to the public |

This is from our survey in December 2026, not a benchmark. We didn't run every code listed. The [report](docs/report/report.md) has the longer version.

### What it cost us

- **More of the code is ours to prove.** OpenFOAM has decades of users. This solver has its own tests and few eyes on it.
- **No Apple GPU.** AMReX has no Metal support, so runs go to a rented NVIDIA H100.
- **It does one job.** The bullet moves only along the bore, and the solver isn't meant for general CFD.

## What to trust

**Nothing here has been checked against a measured suppressor.** Compare cans run with the same settings. Don't read the dB as sound-meter figures.

- **Tested:** shock tubes, moving pistons, narrow gaps, pipe friction and heat, and free jets against published measurements. With a similar flux scheme and no turbulence model, bare-muzzle blast peaks came within 15% of OpenFOAM's.
- **Grid:** the check used two cell sizes. That shows the answer moves little, not that it has settled.
- **Left out:** bullet tilt and baffle strikes, powder still burning after the hand-off, flash, and most of the air the bullet pushes ahead of it in the barrel.
- **Loads:** data covers 9mm, .300 BLK, .22 LR, 5.56/.223, .45 ACP, .40 S&W and 10mm. Only 9mm 147 gr has been run in 3D.

Every check and known limit is in [solver/VALIDATION.md](solver/VALIDATION.md).

## Quick start

You need [uv](https://docs.astral.sh/uv/), and Node.js 22 or newer for the instant estimate.

**From GunCAD Bench:** it installs this solver in your own Modal account, with the download [runner/pack.py](runner/pack.py) makes.

**Instant estimate** (free, no 3D run):

```sh
uv sync
uv run ssim geometry plain --out runs/plain
uv run ssim rom runs/plain --cartridge 9mm-luger --load 147-xtp-ultimate-max
```

That uses a made-up can. For your own, make the folder with `uv run ssim geometry prep my-can.stl --cartridge 9mm-luger --out runs/my-can` ([docs/geometry.md](docs/geometry.md)).

**Full 3D run** on a rented GPU: see [docs/modal.md](docs/modal.md). This costs money, and nothing stops runs at a total. `ssim spend` shows it so far.

`uv run ssim --help` lists every command.

## Layout

| Path | Contents |
|---|---|
| `solver/` | The 3D solver in C++, its tests and [how it was checked](solver/VALIDATION.md) |
| `src/ssim/` | The `ssim` command and everything in Python: `geometry`, `ballistics`, `acoustics`, `thermal`, `results` and `cloud` |
| `runner/` | The download that sets the solver up in someone's own Modal account ([how to make it](runner/pack.py)) |
| `contract/` | What GunCAD Bench needs to know about the solver and its files |
| `rom/` | Source of the instant estimate |
| `data/` | Cartridges, powders, threads, mounts and hand-offs |
| `reference/` | Published jet data and earlier OpenFOAM results |
| `docs/` | One page per part, the [report](docs/report/report.md) on the method, and the [references](docs/references.md) |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for reporting problems and making changes, and [AGENTS.md](AGENTS.md) for coding agents.

## Credits and references

- **[Bad Idea Labs `physics-core`](https://github.com/cameronpsutcliff/bad-idea-labs)** by [cameronpsutcliff](https://github.com/cameronpsutcliff): the instant estimate is adapted from its chamber model, with the author's permission.
- **[AMReX](https://github.com/AMReX-Codes/amrex)**: the grid, refinement and GPU framework the 3D solver is built on.
- **IBHVG2**, from the US Army's research laboratories: the barrel model follows its published method.
- **NASA's [Turbulence Modeling Resource](https://tmbwg.github.io/turbmodels/)**: the jet measurements the solver is tested against.
- **SAAMI, Shooters World, PIBS, Gordon's Reloading Tool, JBM Ballistics and Ballistics by the Inch**: cartridge, powder and velocity data.

Code and data are credited in full in [THIRD_PARTY.md](THIRD_PARTY.md), and the papers are in [docs/references.md](docs/references.md). None of these projects endorses this one.

## Licence

Copyright 2026 The suppressor-sim authors. **[GNU AGPL 3.0 or later](LICENSE)**, with a [permission for NVIDIA's CUDA libraries](LICENSE-EXCEPTION.md): you may use, change and share it, but if you hand out a version, or let people use a changed one over a network, you must give them its full source under the same licence.

One part differs: [`contract/`](contract/) is under the [MIT licence](contract/LICENSE), so any program can work with the solver.

It comes with no warranty. Don't use its results to decide whether something is safe to build or fire.

---

<div align="center">

Sponsored by

<a href="https://guncadbench.com/"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/sponsors/guncad-bench-dark.svg"><img src="docs/images/sponsors/guncad-bench-light.svg" alt="GunCAD Bench" height="44"></picture></a>

in conjunction with

<a href="https://infolink.tech/"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/sponsors/inflnk-dark.svg"><img src="docs/images/sponsors/inflnk-light.svg" alt="INFLNK" height="64"></picture></a>

Compute partner

<a href="https://rend.ai/"><img src="docs/images/sponsors/rend.svg" alt="" height="48"><br><b>Rend</b></a>

</div>
