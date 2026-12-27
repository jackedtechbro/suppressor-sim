# Credits: third-party code and data

## Bad Idea Labs `physics-core`

The instant estimate (`ssim rom`) started from this project by **[cameronpsutcliff](https://github.com/cameronpsutcliff)**: its chain of chambers and its flow between them. Thank you.

- **Source:** https://github.com/cameronpsutcliff/bad-idea-labs, commit `decebd0de5f2976c9090bae5590541816866dc1c`

| Ours | Adapted from |
|---|---|
| `rom/src/gas.ts` | Orifice flow and discharge coefficient in `src/transient-1d.ts` and `src/data/catalog.ts` |
| `rom/src/model.ts` | The chamber chain in `src/transient-1d.ts`. The 1D barrel, the bullet, the two gases, the jet through the bores and the side channels are ours |

`src/ssim/rom/rom.mjs` is built from these files.

**Permission:** on December 27, 2026 the author agreed to these adapted parts being published under the AGPL 3.0 or later, as long as they are credited in the README. Keep that credit there. This covers the adapted parts only, not the rest of `physics-core`.

## Library

The solver is built on [AMReX](https://github.com/AMReX-Codes/amrex) 26.12 (BSD-3-Clause). Its notice is in [runner/licenses/AMReX.txt](runner/licenses/AMReX.txt). On a GPU it also uses NVIDIA's CUDA runtime libraries, under NVIDIA's own terms ([LICENSE-EXCEPTION.md](LICENSE-EXCEPTION.md)).

The Python and TypeScript packages it installs keep their own licences. They are listed in `pyproject.toml` and `rom/package.json`.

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

## Logos

The GunCAD Bench, INFLNK and Rend logos in `docs/images/sponsors/` belong to their owners. They are not covered by this repository's licence.

## Published methods

See [docs/references.md](docs/references.md).
