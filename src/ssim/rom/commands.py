"""`ssim rom ...`"""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from ssim.ballistics.data import cartridge_ids, load_cartridge
from ssim.ballistics.units import INCH
from ssim.rom.reference import can_of, shot_of_handoff

RUNNER = Path(__file__).with_name("cli.mjs")
SHAPE = ("front_z_mm", "rear_z_mm", "od_mm", "max_od_mm")


def estimate(geometry: dict, cartridge: str, load: str, barrel_in: float, handoff: dict | None = None) -> dict:
    """The same numbers the app shows: both run the bundled model."""
    node = shutil.which("node")
    if node is None:
        raise ValueError("the estimate runs in Node.js; install it and try again")
    can = can_of(geometry) | {k: geometry[k] for k in SHAPE if geometry.get(k) is not None}
    setup = {"can": can, "cartridge": cartridge, "load": load, "barrel_in": barrel_in}
    if handoff:
        setup["shot"] = shot_of_handoff(handoff)
    done = subprocess.run([node, str(RUNNER)], input=json.dumps(setup), capture_output=True, text=True, check=False)
    if done.returncode:
        raise ValueError(f"the estimate failed: {done.stderr.strip()}")
    result = json.loads(done.stdout)
    if "error" in result:
        raise ValueError(result["error"])
    return result


def register(subparsers) -> None:
    p = subparsers.add_parser("rom", help="instant estimate of a can, no 3D run",
                              description="Estimate chamber pressures, push on the bolt and dB in a moment. Not a simulation result.")
    p.add_argument("geometry", type=Path, help="folder or geometry.json from `ssim geometry prep`")
    p.add_argument("--cartridge", choices=cartridge_ids(), help="default: the geometry's")
    p.add_argument("--load", help="default: the geometry's")
    p.add_argument("--barrel-in", type=float, help="default: the geometry's barrel length")
    p.add_argument("--handoff", type=Path, help="folder or handoff.json to use instead of the built-in load table")
    p.add_argument("--json", action="store_true", help="print everything, with the traces")
    p.set_defaults(run=_run)


def _open(path: Path, name: str) -> dict:
    return json.loads((path / name if path.is_dir() else path).read_text())


def _run(args) -> int:
    geometry = _open(args.geometry, "geometry.json")
    handoff = _open(args.handoff, "handoff.json") if args.handoff else None
    source, named = (handoff or {}).get("source", {}), geometry.get("cartridge") or {}
    cartridge = source.get("cartridge_id") or args.cartridge or named.get("id")
    load = source.get("load_id") or args.load or named.get("load")
    if not cartridge or not load:
        raise ValueError("give --cartridge and --load")
    load_cartridge(cartridge).load(load)
    barrel = args.barrel_in or geometry["barrel_length_mm"] / 1e3 / INCH
    r = estimate(geometry, cartridge, load, barrel, handoff)
    if args.json:
        print(json.dumps(r, indent=1))
        return 0

    def band(x: dict, digits: int) -> str:
        return f"{x['value']:.{digits}f}  ({x['low']:.{digits}f} to {x['high']:.{digits}f})"

    print(f"ESTIMATE, not a 3D run: {cartridge} {load}, {barrel:.1f} in barrel")
    print(f"  quieter than bare, exit    {band(r['exit_dB'], 0)} dB")
    print(f"  quieter than bare, side    {band(r['side_dB'], 0)} dB")
    print(f"  push on the bolt           {band(r['push'], 2)} x bare")
    print("  blowdown time              " + (f"{r['blowdown_ms']:.1f} ms" if r["blowdown_ms"] else "over 5 ms"))
    print(f"  peak flow out of the can   {r['exit_peak_g_per_s']:.0f} g/s")
    print("  chamber peaks              " + ", ".join(f"{c['id']} {c['value']:.0f}" for c in r["chamber_peaks_kPa"]) + " kPa")
    if near := r["nearest_measured"]:
        c = near["can"]
        print(f"  nearest measured can       {c['name']}, {near['similarity']} % alike outside; third-party scores (0-100): "
              f"muzzle {c['muzzle']}, ear {c['ear']}, overall {c['overall']}")
    for note in r["notes"]:
        print(f"  note: {note}")
    return 0
