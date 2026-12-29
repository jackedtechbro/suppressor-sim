# The `.gcsim` file

One can run and the bare run it is compared with. `ssim pack` writes it, on Modal at the end of a run or locally from a run folder. The code is in `src/ssim/results/`.

Files from before December 27, 2026 end in `.ssim`. Only the name changed.

It is a zip holding `mimetype` (first, uncompressed, `application/x-ssim`), `manifest.json`, the can's STL and the files below. Lengths are in mm from the can's rear face, with z along the bore. Times are in ms from when the bullet leaves the barrel, or from when the gas does in a run with no bullet (`solver.mode` is `bullet` or `kit`).

"Packed" means base64 of gzip.

## Manifest

| Field | What it is |
|---|---|
| `run_id`, `content_sha256` | The run's ID, and a hash over it and every file |
| `setup.material` | The material picked when the run was set up, an id from `src/ssim/thermal/materials.yaml`. Missing when none was picked. It only sets what the app shows first: the heat figures cover every material |
| `setup.mount` | Always a direct thread, because the can's STL already holds any adapter. `solver.mounts` names what was joined to it |
| `setup.mount_file` | Path of the STL of an adapter the user uploaded, as it came: mm, bore on z, z = 0 where the barrel's shoulder rests. It is also part of the can's STL, so don't draw both. Missing otherwise |
| `setup.mount_z_mm` | Where that adapter's z = 0 is in this file's z |
| `results.can.front_dB` | Headline figure: how much quieter than bare, averaged over the exit probes. Bullet runs leave out the two probes on the bullet's path |
| `results.can.in_front_dB` | The same for the one spot in front, `"8.1 dB"`, or `null` when there is no valid figure |
| `results.can.in_front_note` | Why `in_front_dB` is `null`, otherwise `null` |
| `results.can.side_dB` | The same for the spot 300 mm to the side of the muzzle |
| `results.can.gpu`, `wall_s`, `cost_usd` | What this run ran on, how long it took, and its cost in dollars at Modal's list prices, before credits |
| `results.bare.gpu`, `wall_s`, `cost_usd` | The same for the bare run. Several files can share one bare run, so don't add it up across files |
| `results.can.spl_1m_dB`, `spl_1m_dBA`, `spl_ear_dB`, `spl_ear_dBA` | Peak level 1 m from the muzzle (MIL-STD-1474E) and at the shooter's ear, as numbers. The same four are in `results.bare`. `null` when there is no valid figure |
| `results.can.sound` | The rest of the [sound figures](#sound). Also in `results.bare` |
| `results.can.heat` | [Heat into the can](#heat) |
| `results.can.gas_exit_ms` | When propellant gas first leaves the can: its flow through the exit reaches 1% of its highest |
| `results.can.gas_slowed` | How much less push (momentum plus pressure) the gas leaves the front with than from the bare muzzle, 0 to 1, over the time both runs cover |
| `results.can.volume_used` | Share of the space inside that at some moment reaches half the blast chamber's highest pressure, 0 to 1. Half is our choice, so use it to compare designs |
| `results.can.muzzle_K`, `results.can.end_cap_K` | Hottest gas at the muzzle once the bullet is out, and leaving the front cap |
| `results.can.speed_m_s`, `results.bare.speed_m_s` | The bullet's speed when its base is 50 mm past the exit. Only when the gas moved it (`bullet.free`) |
| `results.live.can`, `results.sound` | Paths of the files below, when the run has them |
| `solver.can`, `solver.bare` | The same again with run ID, name, start, end and solver commit |
| `solver.can.solver_version`, `solver.bare.solver_version` | A number that goes up when the same setup can give different figures, as it was when the run started. Lower than the newest means the file is out of date. What each number changed is in `src/ssim/__init__.py` |
| `solver.front_probe` | The probe behind the `front` pressure trace. `r150_a0` is on the bullet's path |
| `solver.notes` | Anything a reader should know about the figures |

`gpu`, `wall_s` and `cost_usd` are `null` when the run doesn't record them.

## Shared copies

An app makes one to share a run. The simulator stores it, serves it to whoever has its token and never makes one itself.

- `shared` is `true` in the manifest, and missing in every other file.
- There is no STL file, no `can.file`, no `setup.mount_file` and no `setup.mount_z_mm`. The simulator refuses a copy that has one.
- `can` in `results/flow-can.json` is **the whole suppressor, only moved along z**, so leaving out the STL alone hides nothing. An app has to tell people that, or put a coarser model there. GunCAD Bench shares the whole one and says so.
- With a coarser model, `loops.can` has to follow it. `plane` shows where the metal is to within one cell, which can be as small as 0.125 mm, so make its cells larger too.
- `run_id` is the copy's own, and `content_sha256` goes with it. Leave out anything a viewer doesn't need: file names, costs, the names in `solver` and its notes.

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

- `times`: one per frame, up to 100. Every saved frame up to 5 ms, not evenly spaced. A run with a bullet starts below 0, with the bullet still in the barrel. Runs from before Dec 25 only saved 3D flow from 20 mm behind the muzzle; `ssim pack` fills in the bore behind that from the mid-plane slices, for the picture only: use the times
- `u`: one packed int8 array per frame, `[3][nz][n][n]` for x, y, z velocity, then z, y, x position. −128 is solid; otherwise the speed is `sign(c) · (c / 127)² · max` in m/s
- `n`, `nz`, `h`: cells across, cells along, cell size
- `R`, `z0`: x and y run from −R to R, and z starts at z0, at cell centres

Runs since 25 December 2026 save a frame every 0.05 ms for the first 3 ms, then every 0.25 ms. Earlier ones have 0.04 ms up to about 0.85 ms with the bullet or 1 ms without it, then 0.25 ms.

### `wide`: the plume farther out

The same fields as `vol`, at the same times, over a larger box with coarser cells. Use it outside `vol` only. Missing in runs that didn't save it.

### `plane` and `planeWide`: the gas on the cut through the bore

On y = 0, at the solver's finest cells and over the same box as `vol`, reaching back to 48 mm behind the muzzle in a run with a bullet. Missing when the run saved no mid-plane files. `planeWide` has the same layout, times and scales in 2 mm cells, out to 120 mm each side and 200 mm past the exit. Use it outside `plane` only; files from before 26 December 2026 don't have it. Runs since then save a frame every 0.025 ms for the first 1.5 ms of the run, then every 0.1 ms. Earlier ones have one every 0.25 ms.

- `nx`, `nz`, `h`, `x0`, `z0`: cells across, cells along, cell size, and the centre of the first cell. The can and bare runs can have different cells
- `times`: one per frame, not evenly spaced. A run with a bullet starts below 0, like `vol`; others can start just before 0
- `fields`: each has `lo`, `hi`, `scale` and `d`, packed uint8 `[time][nx][nz]`

| Field | What it is | Scale |
|---|---|---|
| `pressure` | kPa above the outside air. Anything below it is stored as 0 | log |
| `temperature` | K | linear |
| `density` | kg/m³ | log |
| `mach` | Speed over the local speed of sound | linear |
| `speed` | m/s. Runs without wall friction leave out the part across the cut | linear |
| `gas` | Share of propellant gas, 0 to 1 | linear |
| `schlieren` | How sharply density changes, 0 to 1: `1 − exp(−g / 0.15)`, where g is the relative change per mm | linear |

Code 0 is solid. Otherwise `x = (c − 1) / 254`, and the value is `lo + (hi − lo) · x` for `linear` or `(hi + 1)^x − 1` for `log`.

### The rest

- `sec`: gauge pressure on y = 0 as packed int8 `[time][nx][nz]`, `kPa = 2501^(|c| / 127) − 1` with the sign of c
- `loops`: outlines of the can and barrel cut near y = 0, as `[x, z, x, z, …]`
- `barrel`, `can`: packed STL

## Sound

`results.can.sound` and `results.bare.sound`:

| Field | What it is |
|---|---|
| `reaches_1m_ms` | When the sound gets to the 1 m spot |
| `spectrum` | `{ "hz": [500, … 16000], "dB": […] }`, third-octave bands at 1 m |
| `crack_1m_dBA`, `jet_1m_dBA` | Bullet crack and jet noise at 1 m. `null` when there is none, such as the crack of a subsonic bullet |

`results/sound.json` holds the pressure over time, by run (`can`, `bare`) and spot (`m1`, `ear`): `t0_ms`, `dt_ms` and `Pa`, sound pressure on an even clock.

## Heat

`results.can.heat`:

| Field | What it is |
|---|---|
| `total_J` | Heat into the can from one shot |
| `parts` | `[{ "name": "B1", "J": 210 }]` |
| `string` | `{ "material": "Inconel 718", "limit_K": 980, "rounds_per_min": 60, "shots": [0, 1, …], "K": [293, …] }`, the hottest part after each shot |

## `results/live-can.json`

The can over time. Any of the four series can be missing.

| Field | What it is |
|---|---|
| `t_ms` | One time per sample, rising, not evenly spaced. It starts before 0 in bullet runs |
| `peak_kPa` | Highest pressure anywhere in the can, above the outside air |
| `gas_g` | Propellant gas held in the can |
| `front_K` | Temperature of the gas flowing out at the front cap. The outside air's while nothing flows out |
| `force_N` | Force on the can, plus toward the target |
| `chambers` | `[{ "name": "BC", "z0": 14, "z1": 44, "kPa": […] }]` from the back: `BC`, then `B1` … `Bn`. Average pressure above the outside air, one value per time |

Bullet travel is in `solver.bullet`, for `can` and `bare`: `t_ms`, `base_mm` (z of the bullet's base) and `twist_mm`, how far it travels per turn. A minus means left-hand twist. `twist_mm` is missing when the run didn't spin the bullet.

## Files the pack reads

Besides what the solver writes to `out/`, sound and heat come from two optional files in the run folder, written after the run:

- `post/sound.json`: the four `spl_…` figures and the fields of `sound`, all at the top level, plus `traces`: `{ "m1": { "t0_ms", "dt_ms", "Pa" }, "ear": { … } }`
- `post/heat.json`: the fields of `heat`

Their times are already in ms after the bullet leaves the barrel.

## `results/pressure.json`

`can` and `bare`, each with `front`, `angle` and `side`: `peak` in kPa over the whole run and 420 samples `kPa` on a square-root clock over 5 ms.
