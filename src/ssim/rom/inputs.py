"""What the estimate reads from a geometry and a hand-off."""

import math

AIR = {"gamma": 1.4, "R_J_per_kgK": 287.05, "p_Pa": 101325.0, "T_K": 293.15}


def can_of(geometry: dict) -> dict:
    """The parts of geometry.json the estimate reads."""
    if "chambers" not in geometry:
        raise ValueError("this geometry.json has no chambers; run `ssim geometry prep` again")
    keys = ("id", "z_to_mm", "volume_mm3", "bore_mm", "openings")
    return {
        "muzzle_z_mm": geometry["muzzle_z_mm"],
        "chambers": [{k: c[k] for k in keys if k in c} for c in geometry["chambers"]],
        "chamber_passages": [{k: p[k] for k in ("connects", "volume_mm3", "gas_from_mm", "gas_to_mm", "openings") if k in p}
                             for p in geometry["chamber_passages"]],
    }


def shot_of_handoff(h: dict) -> dict:
    air, motion = h["air"], h["motion"]
    return {
        "barrel_length_m": h["barrel"]["barrel_length_m"],
        "bore_diameter_m": 2 * (h["barrel"]["bore_area_m2"] / math.pi) ** 0.5,
        "distance_m": h["handoff"]["distance_to_muzzle_m"],
        "breech_pressure_Pa": h["handoff"]["breech_pressure_Pa"], "base_pressure_Pa": h["handoff"]["base_pressure_Pa"],
        "T_K": h["handoff"]["mean_gas_T_K"], "v_m_per_s": h["handoff"]["v_m_per_s"], "exit_v_m_per_s": motion["v_m_per_s"][-1],
        "gas": h["gas"], "air": {k: air[k] for k in AIR}, "bullet_outline_m": h["bullet"]["outline_m"],
    }
