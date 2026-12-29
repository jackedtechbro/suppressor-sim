"""What happens in the can over time, and the sound and heat worked out after the run. Times in ms after the bullet leaves."""

import json

import numpy as np

from ssim.results.run import Run, read_csv

MAX_SAMPLES = 1500
# Series the app draws: the solver's column, its scale, and whether to take off the outside pressure.
SERIES = {"peak_kPa": ("can_p_max_Pa", 1e-3, True), "gas_g": ("can_gas_kg", 1e3, False), "front_K": ("cap_T_K", 1, False), "force_N": ("can_force_N", 1, False),
          "outside_air_g": ("can_outside_air_kg", 1e3, False)}
LEVELS = ("spl_1m_dB", "spl_1m_dBA", "spl_ear_dB", "spl_ear_dBA")
# The gas has done its pushing by here, and farther out the cells are too coarse for the drag of the air.
SPEED_AT_M = 0.05


def rounded(values: np.ndarray) -> list[float]:
    return [float(f"{v:.5g}") for v in values]


def air_drawn_in(live: dict) -> np.ndarray | None:
    """Outside air in kg that has come in anywhere but at the front end, less what went back out that way. None for runs that didn't follow it.

    It is what the can has gained plus what has left through the front end, so air sucked back in at the muzzle end doesn't count
    and air that came in and was blown out the front does.
    """
    if "front_outside_air_kg_s" not in live:
        return None
    t, flow, held = live["t_s"], live["front_outside_air_kg_s"], live["can_outside_air_kg"]
    # At time 0 the can holds none and nothing flows, one step before the first row.
    return held + np.r_[0, np.cumsum(np.diff(t) * (flow[1:] + flow[:-1]) / 2)] + flow[0] * t[0] / 2


def air_drawn_in_g(run: Run) -> float | None:
    """The same at the end of the run, in g."""
    path = run.path / "out/live.csv"
    drawn = air_drawn_in(read_csv(path)) if run.can_stl and path.exists() else None
    return None if drawn is None else float(f"{drawn[-1] * 1e3:.3g}")


def live_data(run: Run) -> dict | None:
    """The can's readouts and chamber pressures on one clock, or None when the run didn't save them."""
    out, tables = run.path / "out", {}
    for name in ("live", "chambers"):
        if (out / f"{name}.csv").exists():
            tables[name] = read_csv(out / f"{name}.csv")
    if run.can_stl is None or not tables:
        return None
    own = max((table["t_s"] for table in tables.values()), key=len)
    t = own[np.unique(np.linspace(0, len(own) - 1, min(len(own), MAX_SAMPLES)).astype(int))]
    data = {"t_ms": np.round((t - run.exit_time) * 1e3, 5).tolist(), "chambers": []}
    live, pressures = tables.get("live", {}), tables.get("chambers", {})
    for name, (column, scale, gauge) in SERIES.items():
        if column in live:
            data[name] = rounded(np.interp(t, live["t_s"], live[column] - (run.ambient_Pa if gauge else 0)) * scale)
    if (drawn := air_drawn_in(live)) is not None:
        data["air_drawn_in_g"] = rounded(np.interp(t, live["t_s"], drawn) * 1e3)
    listed = out / "chambers.json"
    for c in json.loads(listed.read_text())["chambers"] if listed.exists() else []:
        if f"p_{c['name']}" in pressures:
            kpa = (np.interp(t, pressures["t_s"], pressures[f"p_{c['name']}"]) - run.ambient_Pa) / 1e3
            ends = {k: round((c[f"{k}_m"] + run.shift) * 1e3, 2) for k in ("z0", "z1")}
            data["chambers"].append({"name": c["name"], **ends, "kPa": rounded(kpa)})
    return data


def gas_exit_ms(run: Run) -> float | None:
    """When propellant gas first flows out of the exit, at 1% of its highest rate."""
    path = run.path / "out/exit.csv"
    if not path.exists():
        return None
    table = read_csv(path)
    flow = table["gas_mdot_kg_s"]
    if flow.max() <= 0:
        return None
    return round(float(table["t_s"][np.argmax(flow >= flow.max() / 100)] - run.exit_time) * 1e3, 4)


def gas_slowed(can: Run, bare: Run, end: float) -> float | None:
    """How much less push the gas leaves the can with than it leaves a bare muzzle with, as a share, up to `end` s after the bullet leaves."""
    push = []
    for run in (can, bare):
        path = run.path / "out/exit.csv"
        if not path.exists():
            return None
        table = read_csv(path)
        during = table["t_s"] - run.exit_time <= end
        push.append(np.trapezoid(table["momentum_N"][during], table["t_s"][during]))
    return round(float(1 - push[0] / push[1]), 3) if push[1] > 0 else None


def gas_temperatures(run: Run) -> dict[str, float]:
    """Hottest gas in K at the muzzle once the bullet is out, and leaving the front cap (average over the opening)."""
    path, found = run.path / "out/live.csv", {}
    if "T_muzzle" in run.probes and path.exists():
        after = run.probes["t_s"] >= run.exit_time
        found = {"muzzle_K": np.nanmax(run.probes["T_muzzle"][after]), "end_cap_K": read_csv(path)["cap_T_K"].max()}
    return {k: round(float(v), 1) for k, v in found.items()}


def bullet_speed(run: Run) -> float | None:
    """The bullet's speed in m/s when its base is SPEED_AT_M past the exit. None for runs that held it at the barrel model's speed."""
    if run.inputs.get("bullet.free", ["0"])[0] != "1" or "bullet_speed_m_per_s" not in run.diag:
        return None
    base, at = run.diag["bullet_base_m"], run.exit_z + SPEED_AT_M
    return round(float(np.interp(at, base, run.diag["bullet_speed_m_per_s"])), 3) if base[-1] >= at else None


def after_run(run: Run) -> tuple[dict, dict | None]:
    """The sound and heat figures for the manifest, and the sound traces, from post/sound.json and post/heat.json."""
    found = {}
    for kind in ("sound", "heat"):
        path = run.path / f"post/{kind}.json"
        found[kind] = json.loads(path.read_text()) if path.exists() else {}
    sound, figures = found["sound"], {}
    if sound:
        figures |= {k: sound.get(k) for k in LEVELS} | {"sound": {k: v for k, v in sound.items() if k not in (*LEVELS, "traces")}}
    if found["heat"] and run.can_stl:
        figures["heat"] = found["heat"]
    return figures, sound.get("traces")
