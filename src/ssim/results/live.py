"""What happens in the can over time, and the sound and heat worked out after the run. Times in ms after the bullet leaves."""

import json

import numpy as np

from ssim.results.run import Run, read_csv

MAX_SAMPLES = 1500
# Series the app draws: the solver's column, its scale, and whether to take off the outside pressure.
SERIES = {"peak_kPa": ("can_p_max_Pa", 1e-3, True), "gas_g": ("can_gas_kg", 1e3, False), "front_K": ("cap_T_K", 1, False), "force_N": ("can_force_N", 1, False)}
LEVELS = ("spl_1m_dB", "spl_1m_dBA", "spl_ear_dB", "spl_ear_dBA")


def rounded(values: np.ndarray) -> list[float]:
    return [float(f"{v:.5g}") for v in values]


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
