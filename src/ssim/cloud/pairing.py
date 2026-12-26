"""Which bare-muzzle run a can run is compared with."""

import json
import re
from pathlib import Path

from ssim.results.pack import FRONT, TRACE_END_MS
from ssim.results.run import Run, check_pair


def _conditions(run: Run) -> tuple:
    """Cell size, refinement and turbulence outside the can, and barrel. Peaks only compare when these agree."""
    p, g = run.inputs, run.geometry
    cells = [(float(hi) - float(lo)) / int(n) for lo, hi, n in zip(p["geometry.prob_lo"], p["geometry.prob_hi"], p["amr.n_cell"])]
    outside = [z for z in p.get("refine.zones", []) if not re.fullmatch(r"can|core|gap\d+", z)]
    return ([round(c, 9) for c in cells], {z: p[f"refine.{z}.level"] for z in outside}, p.get("turb.model"),
            g.get("barrel_bore_mm"))


def _same_load(can: Run, bare: Run) -> bool:
    """Same cartridge and bullet weight. A run from before these were named goes with any; its gas is checked anyway."""
    (a, a_load), (b, b_load) = can.cartridge, bare.cartridge
    return (not a or not b or a == b) and (not a_load or not b_load or a_load.split("-")[0] == b_load.split("-")[0])


def _long_enough(run: Run) -> bool:
    return (run.probes["t_s"][-1] - run.exit_time) * 1e3 >= TRACE_END_MS * (1 - 1e-6)


def matching_bare(can: Run, runs: Path) -> Run | None:
    """The newest finished bare run with the same load, barrel and grid. One with the can's front probe wins, then the same solver."""
    found, pair = [], can.info.get("pair")
    for path in runs.glob("*/run.json"):
        if (path.parent / "geometry/can.stl").exists() or json.loads(path.read_text()).get("status") != "done":
            continue
        try:
            bare = Run(path.parent)
            # Runs from the site name their match, so a newer can never meets a bare run without friction.
            if pair and bare.info.get("pair") != pair:
                continue
            check_pair(can, bare)
            if _conditions(bare) == _conditions(can) and _same_load(can, bare) and _long_enough(bare):
                found.append(bare)
        except (ValueError, KeyError, FileNotFoundError):
            continue
    commit = can.info.get("solver_commit")
    return max(found, key=lambda b: (f"p_{FRONT}" in b.probes, b.info.get("solver_commit") == commit, b.started), default=None)
