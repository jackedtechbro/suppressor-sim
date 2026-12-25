# Running on Modal

`ssim run --modal` runs a solver case on a rented GPU and brings the results back to `runs/<name>/`.

## Setup

The Modal client reads `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` from the environment (Modal: Settings, API Tokens). Keep them out of files. With the keys in the Consoles vault, put this in front of each command:

```sh
secret run --env MODAL_TOKEN_ID --env MODAL_TOKEN_SECRET -- uv run ssim ...
```

## Run a case

```sh
# From a geometry folder. Options after -- go to solver/tools/make_case.py.
ssim run --modal examples/geometry/advanced-final --name adv-147 --gpu h100 --max-hours 6 -- \
  --mode bullet --handoff data/handoffs/9mm-luger-16in/147-xtp-ultimate-max-50mm/handoff.json --gap-cells 2

# From a finished solver input file, with its grid unchanged.
ssim run --modal solver/runs/g3-bare.inputs --name g3-bare
```

| Command | What it does |
|---|---|
| `ssim run --modal ... --detach` | Starts the run and returns. Without `--detach` it waits, and Ctrl-C leaves the run going |
| `ssim fetch <name>` | Waits for a run and downloads its results; `--now` takes what there is, `--fields no` skips the 3D output |
| `ssim run --modal --resume <name>` | Continues a stopped run from its checkpoint, on either GPU |
| `ssim stop <name>` | Cancels a run. It can be resumed from its last checkpoint |
| `ssim runs` | Runs in progress (simulated time, elapsed, cost so far) and past runs. `--all` lists every one, `--json` is for other programs |
| `ssim runs pull <id>` | Downloads a finished run again while Modal still has it, and writes its `.ssim` |
| `ssim runs cancel <id>` | Same as `ssim stop`, by run id or name |
| `ssim spend` | Estimated spend, and what is still running |
| `ssim pack <can run> <bare run>` | Writes a `.ssim` file for SilentLab. Both runs must reach 5 ms after the bullet leaves the barrel |

`--max-hours` (default 6, at most 23.5) stops the run with a checkpoint. A run that could take the total past the cap in `src/ssim/cloud/spend.py` is refused.

## Run history

Every run gets an id. When a can run finishes, `ssim run` packs it with a bare run and saves the `.ssim` in `~/SilentLab/runs`. Set `SILENTLAB_RUNS` to use another folder. The history stays on this machine.

- **Bare run:** the newest finished one with the same load, barrel, bullet or no bullet, and grid outside the can is reused. If there is none, the can run is listed with "no matching bare run yet" and is packed when one finishes. A bare run is never started for you.
- **`runs.json`:** `{"version": 1, "runs": [...]}`, newest first. Each run has `id`, `name`, `can` (null for a bare run), `setup` (`cal`, `load`, `barrel` in inches, `thread`), `mode` (`bullet`, or `kit` without one), `status` (`running`, `done`, `stopped`, `failed`), `gpu`, `started`, `finished`, `wall_s`, `cost_usd`, `solver_commit`, `bare` (the bare run's id), `file` (the `.ssim`) and `note`. The `.ssim` manifest has the same id as `run_id`.
- **On Modal:** a finished run is removed from the volume 7 days later, the next time a run is collected, if its results are on this machine. Stopped and failed runs stay, because they can be resumed.

## How it works

- The image holds the solver built twice, with CUDA for the A100 and H100 and for CPU. The first run after a change in `solver/` rebuilds it, which takes one to two minutes. It is always the committed solver: uncommitted edits are left out. `run.json` records the commit, and a resumed run uses the same one.
- Each run is a self-contained folder: `case.inputs`, `geometry/`, `handoff/`, `out/` and `run.json`. It is uploaded to the Modal Volume `ssim-runs`.
- The solver writes to the container's disk. New results are copied to the volume every two minutes, and the solver writes a checkpoint every ten. If Modal takes the machine away, the run starts again from the last one.
- Checkpoints stay on the volume. Everything else in `out/` is downloaded.
- For geometry folders the grid uses `amr.max_grid_size=128` and `amr.grid_eff=0.7`. A GPU wants few large boxes: with 0.95 the same case has 1048 boxes instead of 127 and takes 3.8 times longer per step.

## If a run doesn't start

`ssim fetch` says so after ten minutes. `modal app logs ssim-<solver commit>` shows whether the container fails, and `ssim stop <name>` cancels it. Modal keeps retrying a container that fails to start, and bills for it.
