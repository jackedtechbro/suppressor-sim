# Solver

3D compressible flow on a fixed, locally refined grid (AMReX), with a can and barrel from STL and a bullet that moves along the bore axis.

## Method

- **Equations:** compressible flow with a turbulence model for jet mixing. No wall friction and no heat loss to walls. Air is an ideal gas and propellant gas is Noble-Abel, mixed by one propellant mass fraction.
- **Scheme:** HLLC, MUSCL-Hancock with van Leer or minmod slopes. `run.scheme=rk2` uses SSP-RK2 instead, for static geometry only. A cell drops to first order where an edge state would approach vacuum.
- **Turbulence:** `turb.model=ke` is a k-epsilon model with Sarkar's compressibility correction. `none` solves plain Euler. `make_case.py` uses `ke`.
- **Walls:** each cell holds 8 x 8 x 8 sub-cells. They give its open volume and the open area of each face. Wall area comes from the difference between opposite faces, so a gas at rest stays at rest. Only the largest connected pocket in a cell is kept, so a wall thinner than a cell doesn't leak.
- **Small cells:** state redistribution with their best-connected neighbours. It conserves mass, momentum and energy.
- **Bullet:** a body of revolution. Its axial position is exact, and axial face areas are averaged over the step, so volume change equals swept volume. A cell the bullet uncovers starts from the gas behind it. What a covered cell still holds moves on to the cell ahead.
- **Refinement:** fixed zones and one time step for all levels. Fluxes and areas at a level boundary come from the fine side.
- **Outer boundary:** `ambient` uses still outside air as the neighbour state, which absorbs outgoing waves.

## Build

```sh
cmake -S solver -B solver/build -DOpenMP_ROOT=/opt/homebrew/opt/libomp -DCMAKE_CXX_FLAGS=-mcpu=native
cmake --build solver/build -j 8
```

For an NVIDIA GPU (needs CUDA 12.2 or newer; tested on an H100):

```sh
cmake -S solver -B solver/build-cuda -DAMReX_GPU_BACKEND=CUDA -DCMAKE_CUDA_ARCHITECTURES=<80 for A100, 89 for L4 and L40S, 90 for H100>
cmake --build solver/build-cuda -j 8
```

GPUs want fewer, bigger boxes than CPUs: add `--set amr.max_grid_size=128 --set amr.grid_eff=0.7` to `make_case.py`.

## Run

From the repo root:

```sh
python3 solver/tools/make_case.py examples/geometry/bare solver/runs/kit-bare.inputs
python3 solver/tools/run_cases.py solver/runs/kit-bare.inputs
```

`make_case.py --mode bullet --handoff <handoff.json>` starts from the barrel model instead. The geometry folder needs `barrel.stl`, `geometry.json` with `muzzle_z_mm`, `front_z_mm`, `barrel_length_mm` and `barrel_bore_mm`, and `can.stl` unless it's a bare muzzle. An STL with holes is refused; a few bad sample lines only print a warning.

Useful options: `--fine-level` sets the cell size in the bore and can, `--core-level` refines the bullet's path inside the can, and `--gap-cells 4` refines each baffle bore until 4 cells fit between it and the bullet.

For blast figures, refine the outside air as well: `--base 0.024 --jet-level 5 --near-level 4 --far-level 3` is the grid that passed the grid study (21 to 24 M cells). The defaults are too coarse there.

A checkpoint is written to `<run.out>/checkpoint` every 10 minutes (`run.checkpoint_wall_s`) and when a run stops early. Add `run.restart=1` to continue from it; the result is identical to an unbroken run. A finished run deletes its checkpoint.

Results go to the folder in `run.out`:

| File | Content |
|---|---|
| `probes.csv` | Pressure and temperature at each probe, every step |
| `diag.csv` | Mass, energy, extremes, bullet position, flow through `run.plane_z` |
| `slice_*.bin` | Mid-plane fields |
| `field_*.bin` | Velocity and pressure in 3D over the can region, 16-bit |

`tools/slices.py` reads both binary formats. `field.dt`, `field.switch_time` and `field.dt_late` set how often 3D fields are written.

## Tests

`python3 solver/tests/run_tests.py [name ...]` runs `sod`, `vacuum`, `sphere`, `closed_box`, `restart`, `nose_crossing`, `shoulder`, `drop_zones`, `piston_mass`, `piston_shock` and `gap`.

`python3 solver/tests/jets.py --jobs 2` compares free jets with published measurements (hours). `python3 solver/tests/fingerprint.py <binary>` hashes three short runs, to show that a refactor changed nothing.
