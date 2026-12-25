"""post/sound.json for a finished run: levels at 1 m and at the shooter's ear."""

import json
from pathlib import Path

import numpy as np

from ssim.acoustics.crack import crack
from ssim.acoustics.fwh import radiate, read_surface, without_barrel, without_bullet
from ssim.acoustics.jet import jet_noise
from ssim.acoustics.levels import BANDS_HZ, describe
from ssim.results.run import Run, read_csv

# SAAMI Z299.6 figure 1. Both microphones are level with the bore, 1.6 m up. The first is 1 m to the left, square to the muzzle
# or the suppressor's front face. The second is 300 mm behind the breech face and 152 mm to the right.
SIDE_M, EAR_BACK_M, EAR_RIGHT_M = 1.0, 0.3, 0.152
SPOTS = {"m1": "1m", "ear": "ear"}


def listeners(run: Run) -> dict[str, np.ndarray]:
    """In the solver's frame: z toward the target, y up, so the shooter's left is +x."""
    breech = run.muzzle - run.geometry["barrel_length_mm"] / 1e3
    return {"m1": np.array([SIDE_M, 0, run.exit_z]), "ear": np.array([-EAR_RIGHT_M, 0, breech - EAR_BACK_M])}


def gases(run: Run) -> tuple[tuple[float, float], tuple[float, float], float]:
    """(gamma, R) of the air and of the propellant gas, and the air's temperature."""
    if run.handoff:
        air, gas = run.handoff["air"], run.handoff["gas"]
        return (air["gamma"], air["R_J_per_kgK"]), (gas["gamma"], gas["R_J_per_kgK"]), air["T_K"]
    given = lambda key: float(run.inputs[f"gas.{key}"][0])  # noqa: E731
    return (given("gamma_air"), given("R_air")), (given("gamma_gas"), given("R_gas")), given("T_ambient")


def sound(run: Run) -> dict:
    air, gas, T0 = gases(run)
    p0 = run.ambient_Pa
    rho0, c0 = p0 / (air[1] * T0), float(np.sqrt(air[0] * air[1] * T0))
    speed = run.handoff["motion"]["v_m_per_s"][-1] if run.handoff else 0.0
    out: dict = {f"spl_{spot}_{unit}": None for spot in SPOTS.values() for unit in ("dB", "dBA")}
    out |= {"reaches_1m_ms": None, "spectrum": None, "crack_1m_dBA": None, "jet_1m_dBA": None, "jet_ear_dBA": None, "notes": []}
    where = listeners(run)

    path = run.path / "out/surface.bin"
    if path.exists():
        barrel = max(run.geometry.get(k) or 0 for k in ("barrel_od_mm", "barrel_body_od_mm")) / 2e3
        surface = without_barrel(read_surface(path), barrel + 1e-3)
        base = nose = np.full(len(surface.t), -np.inf)
        size = 0.0
        if run.handoff:
            bullet = run.handoff["bullet"]["outline_m"]
            base, size = np.interp(surface.t, run.diag["t_s"], run.diag["bullet_base_m"]), 2 * max(r for _, r in bullet)
            nose = base + bullet[-1][0]
        surface = without_bullet(surface, nose, base, size)
        out["traces"] = {}
        for spot, name in SPOTS.items():
            t, p = radiate(surface, where[spot], rho0, c0)
            t = t - run.exit_time
            levels = describe(t, p)
            if np.abs(p).argmax() > 0.95 * len(p):
                out["notes"].append(f"the run ends before the peak passes the {name} spot, so it has no level")
                continue
            out[f"spl_{name}_dB"], out[f"spl_{name}_dBA"] = round(levels["peak_dB"], 2), round(levels["peak_dBA"], 2)
            out[f"exposure_{name}_dBA"] = round(levels["exposure_dBA"], 2)
            if spot == "m1":
                out["reaches_1m_ms"] = round(levels["arrival_s"] * 1e3, 4)
                out["spectrum"] = {"hz": list(BANDS_HZ), "dB": np.round(levels["bands_dB"], 1).tolist()}
            out["traces"][spot] = {"t0_ms": round(t[0] * 1e3, 5), "dt_ms": round((t[1] - t[0]) * 1e3, 6), "Pa": [float(f"{v:.4g}") for v in p]}
    else:
        out["notes"].append("the run recorded no surface around the muzzle, so there are no levels at 1 m or at the ear")

    if run.handoff:
        found = crack(run.handoff["bullet"]["outline_m"], speed, SIDE_M, c0, p0)
        if found:
            out |= {"crack_1m_dBA": round(found["peak_dBA"], 2), "crack_1m_dB": round(found["peak_dB"], 2), "crack_ms": round(found["duration_s"] * 1e3, 4),
                    "crack_heard_from_mm": round(found["heard_from_m"] * 1e3), "bullet_mach": round(found["mach"], 3)}
            out["notes"].append("the crack is the level 1 m to the side of the bullet's path, downrange; it never reaches a microphone "
                                "level with the muzzle, or the shooter, directly")

    path = run.path / "out/exit.csv"
    if path.exists():
        flow = read_csv(path)
        for spot, name in SPOTS.items():
            found = jet_noise(flow, (0, 0, run.exit_z), where[spot], air, gas, p0, T0)
            if found:
                out[f"jet_{name}_dBA"] = round(found["level_dBA"], 2)
                if spot == "m1":
                    out["jet"] = {"speed_m_s": round(found["speed_m_s"], 1), "total_T_K": round(found["total_T_K"], 1),
                                  "exposure_1m_dBA": round(found["exposure_dBA"], 2),
                                  "spectrum": {"hz": list(BANDS_HZ), "dB": np.round(found["bands_dB"], 1).tolist()}}
    return out


def write_post(folder: Path, name: str, data: dict) -> Path:
    path = Path(folder) / "post" / f"{name}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, indent=1, allow_nan=False) + "\n")
    return path
