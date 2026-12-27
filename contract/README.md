# The contract

What another program needs to set up runs, start them and read their results. GunCAD Bench keeps a copy of this folder and nothing else from this repo.

| File | What it is |
|---|---|
| `version.json` | `contract` goes up when something here changes meaning or goes away. New optional fields don't raise it. `format` is the `.ssim` format |
| `data.json` | Threads, adapters, calibers with their loads and bullet outlines, materials, GPU prices and time limits |
| `sample.ssim` | One finished run, packed by the current code |
| `chambers/` | Two suppressors and the chambers `ssim.geometry.chambers` finds in them. A copy of the method has to agree: volumes within 1%, ends within 0.1 mm, bores within 0.02 mm, openings within 5% |

The `.ssim` format is in [ssim-format.md](../docs/ssim-format.md).

`ssim contract` writes `version.json`, `data.json` and `chambers/`. Run it after a change in `data/`, the materials, the loads or the prices; a test fails until then. `sample.ssim` and this page are kept by hand.

To update Bench: `node scripts/sim-contract.mjs <this repo>` in its own repo.

Fields in a `.ssim` file are only ever added, so every reader has to ignore the ones it doesn't know.
