# The `.ssim` file

One can run and the bare run it is compared with. `ssim pack` writes it, on Modal at the end of a run or locally from a run folder. The code is in `src/ssim/results/`.

It is a zip holding `mimetype` (first, uncompressed, `application/x-ssim`), `manifest.json`, the can's STL and the files below. Lengths are in mm from the can's rear face, with z along the bore. Times are in ms from when the bullet leaves the barrel, or from when the gas does in a run with no bullet (`solver.mode` is `bullet` or `kit`).

"Packed" means base64 of gzip.

## Manifest

| Field | What it is |
|---|---|
| `run_id`, `content_sha256` | The run's ID, and a hash over it and every file |
| `results.can.front_dB` | Headline figure: how much quieter than bare, averaged over the exit probes. Bullet runs leave out the two probes on the bullet's path |
| `results.can.in_front_dB` | The same for the one spot in front, `"8.1 dB"`, or `null` when there is no valid figure |
| `results.can.in_front_note` | Why `in_front_dB` is `null`, otherwise `null` |
| `results.can.side_dB` | The same for the spot 300 mm to the side of the muzzle |
| `results.can.gpu`, `wall_s`, `cost_usd` | What this run ran on, how long it took, and its cost in dollars at Modal's list prices, before credits |
| `results.bare.gpu`, `wall_s`, `cost_usd` | The same for the bare run. Several files can share one bare run, so don't add it up across files |
| `solver.can`, `solver.bare` | The same again with run ID, name, start, end and solver commit |
| `solver.front_probe` | The probe behind the `front` pressure trace. `r150_a0` is on the bullet's path |
| `solver.notes` | Anything a reader should know about the figures |

`gpu`, `wall_s` and `cost_usd` are `null` when the run doesn't record them.

## `results/flow-can.json` and `results/flow-bare.json`

### `paths`: gas streamlines in 3D

Each path follows one bit of gas through the changing flow over the first 3 ms. Paths stay out of the metal, to within about half a millimetre.

- `n`: points in each path, in order
- `d`: packed little-endian int16, five values per point, path after path

| Value | Meaning | Unit |
|---|---|---|
| 0 | x | 0.01 mm |
| 1 | z | 0.01 mm |
| 2 | time | 0.0001 ms |
| 3 | speed | 0.05 m/s |
| 4 | y | 0.01 mm |

y comes last because files packed before it existed hold 0 there: their paths are flat, on y = 0. Points are at least 1.1 mm apart.

### `vol`: velocity in 3D

- `times`: one per frame, up to 100. Every saved frame from 0 to 5 ms, not evenly spaced: use the times
- `u`: one packed int8 array per frame, `[3][nz][n][n]` for x, y, z velocity, then z, y, x position. −128 is solid; otherwise the speed is `sign(c) · (c / 127)² · max` in m/s
- `n`, `nz`, `h`: cells across, cells along, cell size
- `R`, `z0`: x and y run from −R to R, and z starts at z0, at cell centres

Runs since 25 December 2026 save a frame every 0.05 ms for the first 3 ms, then every 0.25 ms. Earlier ones have 0.04 ms up to about 0.85 ms with the bullet or 1 ms without it, then 0.25 ms.

### `plane`: the gas on the cut through the bore

On y = 0, at the solver's finest cells and over the same box as `vol`. Missing when the run saved no mid-plane files.

- `nx`, `nz`, `h`, `x0`, `z0`: cells across, cells along, cell size, and the centre of the first cell. The can and bare runs can have different cells
- `times`: one per frame, not evenly spaced. The first can be just before 0
- `fields`: each has `lo`, `hi`, `scale` and `d`, packed uint8 `[time][nx][nz]`

| Field | What it is | Scale |
|---|---|---|
| `pressure` | kPa above the outside air. Anything below it is stored as 0 | log |
| `temperature` | K | linear |
| `density` | kg/m³ | log |
| `mach` | Speed over the local speed of sound | linear |
| `speed` | m/s, without the part across the cut | linear |
| `gas` | Share of propellant gas, 0 to 1 | linear |
| `schlieren` | How sharply density changes, 0 to 1: `1 − exp(−g / 0.15)`, where g is the relative change per mm | linear |

Code 0 is solid. Otherwise `x = (c − 1) / 254`, and the value is `lo + (hi − lo) · x` for `linear` or `(hi + 1)^x − 1` for `log`.

### The rest

- `sec`: gauge pressure on y = 0 as packed int8 `[time][nx][nz]`, `kPa = 2501^(|c| / 127) − 1` with the sign of c
- `loops`: outlines of the can and barrel cut near y = 0, as `[x, z, x, z, …]`
- `barrel`, `can`: packed STL

## `results/pressure.json`

`can` and `bare`, each with `front`, `angle` and `side`: `peak` in kPa over the whole run and 420 samples `kPa` on a square-root clock over 5 ms.
