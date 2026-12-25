"""Writes the barrel-model results the browser needs: the gas and bullet at the hand-off for every load and barrel length.

Run with `python -m ssim.rom.loads` after the cartridge or powder data changes.
"""

import json
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from ssim.ballistics.data import cartridge_ids, load_cartridge, load_powder
from ssim.ballistics.handoff import build
from ssim.ballistics.units import INCH
from ssim.rom.reference import AIR

OUT = Path(__file__).resolve().parents[3] / "rom/src/loads.json"
RANGES_IN = {"223-rem": (7, 24), "300-blk": (5, 24)}
OTHERS_IN = (3, 20)
STATES = ("breech_pressure_Pa", "base_pressure_Pa", "mean_gas_T_K", "v_m_per_s")


def entry(job: tuple[str, str]) -> dict:
    cartridge = load_cartridge(job[0])
    load = cartridge.load(job[1])
    powder = load_powder(load.powder_id)
    low, high = RANGES_IN.get(cartridge.id, OTHERS_IN)
    rows = []
    for inches in range(low, high + 1):
        with warnings.catch_warnings():
            # Unburnt powder at the hand-off is expected in the shortest barrels.
            warnings.simplefilter("ignore")
            h, _ = build(cartridge, load, powder, inches * INCH, ahead="ambient")
        rows.append([float(f"{h['handoff'][k]:.6g}") for k in STATES] + [float(f"{h['motion']['v_m_per_s'][-1]:.6g}")])
    return {
        "cartridge": cartridge.id, "cartridge_name": cartridge.name, "load": load.id,
        "bullet_g": round(load.bullet.mass_kg * 1e3, 3), "bullet_mm": round(load.bullet.diameter_m * 1e3, 3),
        "default_barrel_in": round(cartridge.default_barrel / INCH, 2),
        "bore_diameter_m": float(f"{2 * (cartridge.bore_area / np.pi) ** 0.5:.6g}"), "distance_m": h["handoff"]["distance_to_muzzle_m"],
        "gas": h["gas"], "outline_m": [[float(f"{v:.5g}") for v in p] for p in h["bullet"]["outline_m"]],
        "barrel_from_in": low, "states": rows,
    }


def main() -> None:
    jobs = [(c, load) for c in cartridge_ids() for load in load_cartridge(c).loads]
    with ProcessPoolExecutor(4) as pool:
        entries = list(pool.map(entry, jobs))
    lines = ",\n".join(json.dumps(e, separators=(",", ":")) for e in entries)
    OUT.write_text(f'{{"air":{json.dumps(AIR)},"loads":[\n{lines}\n]}}\n')
    print(f"wrote {OUT}: {len(entries)} loads, {OUT.stat().st_size / 1024:.0f} kB")


if __name__ == "__main__":
    main()
