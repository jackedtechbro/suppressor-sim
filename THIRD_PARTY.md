# Third-party code and data

## Library

The solver is built on [AMReX](https://github.com/AMReX-Codes/amrex) 26.12 (BSD-3-Clause).

## Data

| Source | Used for |
|---|---|
| SAAMI Z299.1, Z299.3 and Z299.4 | Chambers, bores and maximum pressures |
| SAAMI Z299.6-2025 | Microphone positions and thread tolerances |
| Shooters World load data | Charges, velocities and pressures the barrel model is fitted to |
| PIBS propellant table (Unlicense) | Starting values for powders |
| Gordon's Reloading Tool community data (CC0) | 9mm case volume |
| JBM Ballistics | Bullet lengths |
| Ballistics by the Inch | Velocity against barrel length |

The exact page behind each number is in its file under `data/`.

## Published methods

| Method | Source |
|---|---|
| Barrel model, heat loss | IBHVG2 (BRL-TR-2829, ARL-SR-0515), Nordheim's friction factor |
| Jet mixing | k-epsilon with Sarkar et al. (J. Fluid Mech. 227, 1991) and Abdol-Hamid et al. (J. Fluids Eng. 126, 2004) |
| Wall friction and heat | Spalding (1961), van Driest (1951), Kader (1981), Nikuradse (1933) |
| Sound carried to the microphones | Ffowcs Williams and Hawkings (1969), Spalart and Shur (2009) |
| Bullet crack | Whitham (1952) |
| Jet noise | Stone, NASA TM X-71618 (1974), and NASA/TM-2009-215524 |
| Cooling between shots | Churchill and Chu (1975) |

## Bad Idea Labs `physics-core`

- **Author:** cameronpsutcliff
- **Source:** https://github.com/cameronpsutcliff/bad-idea-labs, commit `decebd0de5f2976c9090bae5590541816866dc1c`
- **Permission:** we work in the same group, and the maintainer confirmed on December 25, 2026 that we may use any of its code or ideas with credit. The repository has no licence file, so ask the author before publishing the files below or passing them on outside the group.

| Ours | Adapted from |
|---|---|
| `rom/src/gas.ts` | Orifice flow and discharge coefficient in `src/transient-1d.ts` and `src/data/catalog.ts` |
| `rom/src/model.ts` | The chamber chain in `src/transient-1d.ts` |
| `rom/src/measured.ts` | `ROSETTA_BENCHMARKS` in `src/data/catalog.ts` and the similarity in `src/calibration.ts` |

`src/ssim/rom/rom.mjs` is built from these files.

We are told the scores in `measured.ts` trace to PEW Science's published tests of real cans. We haven't checked that, and neither the author nor this project is affiliated with or endorsed by PEW Science.
