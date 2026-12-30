# The flow while a run goes

An app can draw the gas flow before the run is done. These frames are **unfinished and unprocessed**: nobody has checked that the run will end well, and there are no streamlines, no plume farther out and no sound or heat. Use the [`.gcsim` file](gcsim-format.md) as soon as it is there. Nothing in a results file comes from these frames.

Only runs started from an app have them, from installer 1.10.0 on. The bare run beside a can's run has none.

## Asking for them

1. In `GET /library`, a run under way with frames has `"frames": {"count": 12, "to_ms": 0.293}`. Without `frames` there is nothing to fetch. `to_ms` is on the clock below, while `live.t_ms` is on the solver's own.
2. `GET /library/<id>/live` lists the frames.
3. `GET /library/<id>/live/<n>` gives one. A frame never changes, so fetch each `n` once.

Both need the key. They answer 404 when the run has no such frame, has ended or is `stopped`. The frames are deleted once the results file is in the history, and when the run fails, is cancelled or is deleted. A stopped run keeps them, and going on with it adds to them.

## The clock

Lengths are in mm and times in ms, on the same axes and clock as in the run's results file: z = 0 at the rear of the can with its adapter, and time 0 when the bullet's base leaves the barrel.

The solver starts with the bullet still 50 mm inside the barrel and only finds out when it leaves by getting there. **So no frame is listed until then.** The first ones then come together, with times below 0.

## The list

```json
{
  "format": 1,
  "exit_ms": 0.147,
  "vol": {"n": 40, "nz": 164, "R": 39.0, "z0": -55.05, "h": 2.0},
  "sec": {"nx": 40, "nz": 164, "x0": -39.0, "z0": -55.05, "h": 2.0},
  "muzzle_mm": 14.35, "front_mm": 191.95, "shift_mm": 0.0, "twist_mm": 254.0,
  "frames": [{"n": 0, "t_ms": -0.147, "bullet_mm": -35.65}, {"n": 1, "t_ms": -0.107, "bullet_mm": -22.022}]
}
```

| Field | What it is |
|---|---|
| `format` | Goes up when something here changes meaning. Don't draw one you don't know |
| `exit_ms` | When the bullet left, on the solver's clock: `live.t_ms - exit_ms` is how far the run is on this one |
| `vol`, `sec` | The grids of velocity and pressure, as in [`vol`](gcsim-format.md#vol-velocity-in-3d) and [`sec`](gcsim-format.md#the-rest). The same for every frame |
| `muzzle_mm`, `front_mm` | z of the muzzle and of the can's front |
| `shift_mm` | How far the can's own rear face, z = 0 in the solver, sits from z = 0 here. Above 0 when an adapter sticks out behind it |
| `twist_mm` | How far the bullet travels per turn, minus for left-hand twist. `null` when the run doesn't turn it |
| `frames` | In order of time. `n` is the frame's number and `bullet_mm` the z of the bullet's base. Between two frames the bullet's speed is close to steady |

## A frame

```json
{"n": 1, "t_ms": -0.107, "bullet_mm": -22.022, "max": 950, "u": "H4sI…", "p": "H4sI…"}
```

- `u`: velocity, packed exactly like one entry of `vol.u`, but **with this frame's own `max`**. −128 is solid, or under the bullet. Otherwise the speed is `sign(c) · (c / 127)² · max` in m/s. To put frames on one scale `M`, multiply the codes by `sqrt(max / M)`
- `p`: gauge pressure on y = 0, packed like `sec.p` but for one moment, `[nx][nz]`. Its scale is fixed

The last frame is the first one at or after 5 ms, about where a results file's `vol` ends. The solver goes on for a while after it.
