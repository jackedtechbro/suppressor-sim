# Third-party code and data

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

Showing the estimate as gas moving through the can is an idea from the project's web app, whose particles also follow the shape instead of a solved flow. The code in `app/src/lib/flow.ts` is ours.

We are told the scores in `measured.ts` trace to PEW Science's published tests of real cans. We haven't checked that, and neither the author nor this project is affiliated with or endorsed by PEW Science.
