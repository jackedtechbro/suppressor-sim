"""Local run history: `runs.json` and the finished .ssim files, in one folder on this machine."""

import fcntl
import json
import os
import re
import secrets
from contextlib import contextmanager
from pathlib import Path

from ssim.cloud.remote import sha256
from ssim.results.pack import TRACE_END_MS, setup_of, write
from ssim.results.run import Run, check_pair

FOLDER_ENV = "SILENTLAB_RUNS"
KEPT = ("name", "mode", "status", "gpu", "started", "finished", "wall_s", "cost_usd", "solver_commit", "reason")
NO_BARE = "no matching bare run yet"


def folder() -> Path:
    return Path(os.environ.get(FOLDER_ENV) or "~/SilentLab/runs").expanduser()


def new_id() -> str:
    return secrets.token_hex(4)


def read() -> list[dict]:
    path = folder() / "runs.json"
    return json.loads(path.read_text())["runs"] if path.exists() else []


@contextmanager
def _editing():
    """The entries by id, saved on the way out. Runs that finish together take turns."""
    folder().mkdir(parents=True, exist_ok=True)
    with open(folder() / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        entries = {e["id"]: e for e in read()}
        yield entries
        part = folder() / "runs.json.part"
        newest = sorted(entries.values(), key=lambda e: e.get("started") or "", reverse=True)
        part.write_text(json.dumps({"version": 1, "runs": newest}, indent=2) + "\n")
        part.replace(folder() / "runs.json")


def find(key: str) -> dict:
    """An entry by id, or by the name of its newest run."""
    entries = read()
    found = [e for e in entries if e["id"] == key] or [e for e in entries if e["name"] == key]
    if not found:
        raise ValueError(f"no run {key}. `ssim runs` lists them")
    return found[0]


def _describe(run_dir: Path, info: dict) -> dict:
    entry = {"id": info["run_id"], **{k: info.get(k) for k in KEPT}, "can": None, "setup": None}
    try:
        run = Run(run_dir, has_results=False)
        setup = setup_of(run, [])
    except (ValueError, KeyError, FileNotFoundError):
        # Runs on odd geometry can still be listed.
        return entry | {"can": info.get("case")}
    if run.can_stl:
        entry["can"] = info.get("case") or run.geometry.get("source", {}).get("file") or run.geometry.get("style") or "can"
    return entry | {"setup": {k: setup[k] for k in ("cal", "load", "barrel", "thread")}}


def _info(run_dir: Path) -> dict:
    """run.json, with an id added to runs from before there were ids."""
    path = run_dir / "run.json"
    info = json.loads(path.read_text())
    if "run_id" not in info:
        info["run_id"] = new_id()
        path.write_text(json.dumps(info, indent=2) + "\n")
    return info


def save(run_dir: Path) -> dict:
    """Add or refresh one run's entry."""
    info = _info(run_dir)
    fresh = _describe(run_dir, info)
    with _editing() as entries:
        kept = {"bare": None, "file": None, "sha256": None, "note": None} | entries.get(info["run_id"], {})
        entries[info["run_id"]] = entry = kept | fresh
    return entry


def import_all(runs: Path) -> None:
    """Take in run folders that the index doesn't have yet, or has with an old status."""
    known = {e["id"]: e["status"] for e in read()}
    for path in runs.glob("*/run.json"):
        info = json.loads(path.read_text())
        if known.get(info.get("run_id")) != info["status"]:
            save(path.parent)


def _conditions(run: Run) -> tuple:
    """Cell size, refinement and turbulence outside the can, barrel and load. Peaks only compare when these agree."""
    p, g = run.inputs, run.geometry
    cells = [(float(hi) - float(lo)) / int(n) for lo, hi, n in zip(p["geometry.prob_lo"], p["geometry.prob_hi"], p["amr.n_cell"])]
    outside = [z for z in p.get("refine.zones", []) if not re.fullmatch(r"can|core|gap\d+", z)]
    return [round(c, 9) for c in cells], {z: p[f"refine.{z}.level"] for z in outside}, p.get("turb.model"), g.get("barrel_bore_mm"), g.get("cartridge")


def matching_bare(can: Run, runs: Path) -> Run | None:
    """The newest finished bare run with the same load, barrel and grid. The same solver version wins."""
    found = []
    for path in runs.glob("*/run.json"):
        if (path.parent / "geometry/can.stl").exists() or json.loads(path.read_text()).get("status") != "done":
            continue
        try:
            bare = Run(path.parent)
            check_pair(can, bare)
            if _conditions(bare) == _conditions(can) and _long_enough(bare):
                found.append(bare)
        except (ValueError, KeyError, FileNotFoundError):
            continue
    commit = can.info.get("solver_commit")
    return max(found, key=lambda b: (b.info.get("solver_commit") == commit, b.started), default=None)


def _long_enough(run: Run) -> bool:
    return (run.probes["t_s"][-1] - run.exit_time) * 1e3 >= TRACE_END_MS * (1 - 1e-6)


def pack_run(run_dir: Path, runs: Path) -> dict:
    """Write a finished can run's .ssim into the history folder, or note why there isn't one."""
    entry = save(run_dir)
    if entry["status"] != "done" or not (run_dir / "geometry/can.stl").exists():
        return entry
    change = {"note": None}
    try:
        can = Run(run_dir)
        bare = matching_bare(can, runs)
        if bare is None:
            change["note"] = NO_BARE
        else:
            out = folder() / f"{entry['name']}-{entry['id']}.ssim"
            write(run_dir, bare.path, out)
            change |= {"file": str(out), "sha256": sha256(out), "bare": _info(bare.path)["run_id"]}
            if bare.info.get("solver_commit") != can.info.get("solver_commit"):
                change["note"] = "the bare run used another solver version"
    except (ValueError, KeyError, FileNotFoundError) as error:
        change["note"] = f"not packed: {error}"
    with _editing() as entries:
        entries[entry["id"]] |= change
        return entries[entry["id"]]


def finish(run_dir: Path, runs: Path) -> list[dict]:
    """Pack a run that just ended. A bare run also completes the can runs that waited for one."""
    entry = pack_run(run_dir, runs)
    if entry["status"] != "done" or (run_dir / "geometry/can.stl").exists():
        return [entry]
    waiting = [runs / e["name"] for e in read() if e["note"] == NO_BARE and (runs / e["name"] / "run.json").exists()]
    return [entry, *(pack_run(d, runs) for d in waiting)]
