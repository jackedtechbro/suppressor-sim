"""Runs started from SilentLab in the browser: everything `ssim run` does on the Mac, done in a Modal container instead."""

import hashlib
import json
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from ssim.cloud import remote, spend

INCOMING = "_incoming"
SPENT = "_spent"
# From docs/modal.md, "Time and cost": the settings every can and its bare run share.
GRID = ["--base", "0.032", "--jet-level", "5", "--near-level", "4", "--far-level", "3"]
SETTINGS = ["amr.max_grid_iterations=100"]
GAP_CELLS = "2"
HANDOFF_MM = 50
# A bare run took 18 to 20 minutes.
BARE_HOURS = 0.75
MIN_HOURS, MAX_HOURS = 0.5, 3.0
PREPARE_S = 1800
LIVE = ("preparing", "queued", "running", "packing")

# The app's names for each load, as in app/src/lib/estimate.ts.
LOADS = {
    "9mm": ("9mm-luger", {"147 gr subsonic": "147-xtp-ultimate-max", "124 gr": "124-xtp-ultimate-max", "115 gr": "115-xtp-ultimate-max"}),
    ".300 BLK": ("300-blk", {"Subsonic": "220-sub-socom-start", "Supersonic": "125-super-socom-max"}),
    ".22 LR": ("22-lr", {"40 gr": "40-minimag-16in"}),
    "5.56": ("223-rem", {"55 gr": "55-fmj-tactical-max"}),
    ".45 ACP": ("45-acp", {"230 gr": "230-xtp-ultimate-max"}),
    ".40": ("40-sw", {"180 gr": "180-xtp-ultimate-max"}),
    "10mm": ("10mm-auto", {"180 gr": "180-xtp-ultimate-max"}),
}


def records() -> list[dict]:
    return [json.loads(f.read_text()) for f in (remote.VOLUME / remote.PENDING).glob("*.json")]


def record(run_id: str) -> dict | None:
    path = remote.VOLUME / remote.PENDING / f"{run_id}.json"
    return json.loads(path.read_text()) if path.exists() else None


def put(run: dict, **changes) -> dict:
    path = remote.VOLUME / remote.PENDING / f"{run['run_id']}.json"
    path.parent.mkdir(exist_ok=True)
    run = run | changes
    path.write_text(json.dumps(run))
    return run


# --- money ------------------------------------------------------------------------------------------------------------

def paid(run_id: str, gpu: str, seconds: float) -> None:
    """Remember what a run cost. The total is counted from these until Modal's own figure catches up."""
    folder = remote.VOLUME / SPENT
    folder.mkdir(exist_ok=True)
    now = time.time()
    (folder / f"{run_id}-{int(now)}.json").write_text(json.dumps({"at": now, "usd": round(spend.cost(gpu.lower(), seconds), 4)}))


def budget(base_usd: float, base_at: float) -> dict:
    """`base_usd` is the total when the site was set up; every run that ended since then left a note of its cost."""
    notes = [json.loads(f.read_text()) for f in (remote.VOLUME / SPENT).glob("*.json")]
    so_far = base_usd + sum(n["usd"] for n in notes if n["at"] > base_at)
    held = sum(r.get("max_usd") or 0 for r in records() if r["state"] in LIVE)
    return {"spent_usd": round(so_far, 2), "held_usd": round(held, 2), "limit_usd": spend.START_LIMIT_USD, "cap_usd": spend.CAP_USD}


# --- starting ---------------------------------------------------------------------------------------------------------

def _geometry(stl: Path | None, setup: dict, out: Path) -> None:
    from ssim.geometry.prep import prepare

    cartridge, loads = LOADS[setup["cal"]]
    can = {}
    if stl:
        can = {"units": setup["unit"], "axis": setup["axis"], "mount_end": "front" if setup["flip"] else "rear", "runout_mm": setup.get("runout"),
               "yaw_deg": setup.get("tilt"), "mounts": [setup["mount"]] if setup.get("mount") else []}
    made = prepare(stl, cartridge, setup["barrel"] * 25.4, barrel_thread=setup["thread"], thread_length_mm=setup["threadLen"],
                   load_id=loads[setup["load"]], **can)
    if not made.ok:
        raise ValueError("; ".join(i.message for i in made.issues if i.level == "error"))
    made.write(out)


def _handoff(setup: dict, out: Path) -> Path:
    from ssim.ballistics import handoff
    from ssim.ballistics.data import load_cartridge, load_powder
    from ssim.ballistics.units import INCH

    cartridge_id, loads = LOADS[setup["cal"]]
    cartridge = load_cartridge(cartridge_id)
    load = cartridge.load(loads[setup["load"]])
    document, result = handoff.build(cartridge, load, load_powder(load.powder_id), setup["barrel"] * INCH, HANDOFF_MM / 1000, "ambient")
    return handoff.write(out, document, result)


def pair_key(case_dir: Path, solver: str) -> str:
    """The same for a can run and the bare run it can be compared with: shot, grid outside the can, physics and solver."""
    from ssim.cloud.pairing import _conditions
    from ssim.results.run import Run

    run = Run(case_dir, has_results=False)
    physics = {k: v for k, v in run.inputs.items() if k.startswith(("turb.", "wall.", "gas."))}
    same = [_conditions(run), physics, run.handoff, solver]
    return hashlib.sha256(json.dumps(same, sort_keys=True).encode()).hexdigest()[:16]


def _has_bare(pair: str) -> bool:
    """Whether a bare run with this key has finished or is on its way."""
    for path in remote.VOLUME.glob("*/run.json"):
        info = json.loads(path.read_text())
        if info.get("pair") == pair and not (path.parent / "geometry/can.stl").exists():
            waiting = record(info["run_id"])
            if info.get("status") == "done" or (waiting and waiting["state"] in LIVE):
                return True
    return False


def begin(run_id: str, setup: dict, solver: str, base_usd: float, base_at: float, launch) -> None:
    """Check the can, write its case, make sure the money is there, and start it with a bare run if it needs a new one.

    `launch(name, gpu, hours)` starts the solver and returns the call's id.
    """
    from ssim.cloud import case

    mine = record(run_id)
    if mine is None or mine["state"] != "preparing":
        return
    mine = put(mine, call_id=remote._call_id())
    remote._commit()
    stl = remote.VOLUME / INCOMING / f"{run_id}.stl"
    made: list[Path] = []
    try:
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            handoff = _handoff(setup, work / "handoff")
            _geometry(stl, setup, work / "can")
            _geometry(None, setup, work / "bare")
            options = ["--mode", "bullet", "--handoff", str(handoff), *GRID]
            case.prepare(work / "can", work / "cases/can", [*options, "--gap-cells", GAP_CELLS], SETTINGS, True)
            case.prepare(work / "bare", work / "cases/bare", options, SETTINGS, True)
            pair, gpu = pair_key(work / "cases/can", solver), mine["gpu"]
            wanted = [("can", mine["name"], run_id, setup["hours"])]
            if not _has_bare(pair):
                bare_id = hashlib.sha256(f"bare {run_id}".encode()).hexdigest()[:8]
                wanted.insert(0, ("bare", f"bare-{bare_id}", bare_id, BARE_HOURS))
            most = {role: spend.rate(gpu.lower()) * (hours + remote.GRACE_S / 3600) for role, _, _, hours in wanted}
            now = budget(base_usd, base_at)
            total = now["spent_usd"] + now["held_usd"] + sum(most.values())
            if total > now["limit_usd"]:
                raise ValueError(f"Not started: the total could reach ${total:.2f}, and nothing starts past ${now['limit_usd']:.0f}. A shorter time limit may fit")
            started = datetime.now(timezone.utc).isoformat(timespec="seconds")
            for role, name, one, hours in wanted:
                folder = remote.VOLUME / name
                shutil.copytree(work / "cases" / role, folder)
                made.append(folder)
                stop = case.read_inputs(folder / "case.inputs").get("run.stop_time")
                info = {"name": name, **({"title": setup["name"]} if role == "can" else {}), "mode": "bullet", "wall_s": 0, "cost_usd": 0, "run_id": one, "case": setup["name"] if role == "can" else "bare",
                        "gpu": gpu, "started": started, "status": "running", "solver_commit": solver, "max_usd": round(most[role], 2), "pair": pair}
                (folder / "run.json").write_text(json.dumps(info))
                entry = mine if role == "can" else {"run_id": one, "name": name, "case": "bare", "gpu": gpu, "site": True, "for": run_id}
                put(entry, state="queued", started=started, stop_ms=float(stop) * 1e3 if stop else None, max_usd=round(most[role], 2), pair=pair)
            remote._commit()
            for role, name, one, hours in wanted:
                put(record(one), call_id=launch(name, gpu.lower(), hours))
            remote._commit()
    except Exception as error:
        text = str(error).strip().splitlines()[-1] if str(error).strip() else type(error).__name__
        for run in records():
            if run["run_id"] == run_id or run.get("for") == run_id:
                put(run, state="failed", reason=text[:300])
        remote._commit()
    finally:
        stl.unlink(missing_ok=True)
        remote._commit()


def resume(run_id: str, hours: float, base_usd: float, base_at: float, launch) -> dict:
    """Go on from the last checkpoint of a run that ran out of time."""
    mine = record(run_id)
    if mine is None or mine["state"] != "stopped":
        raise ValueError("Only a run that ran out of time can go on")
    most, now = spend.rate(mine["gpu"].lower()) * (hours + remote.GRACE_S / 3600), budget(base_usd, base_at)
    total = now["spent_usd"] + now["held_usd"] + most
    if total > now["limit_usd"]:
        raise ValueError(f"Not started: the total could reach ${total:.2f}, and nothing starts past ${now['limit_usd']:.0f}. A shorter time limit may fit")
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    path = remote.VOLUME / mine["name"] / "run.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"started": started, "status": "running", "max_usd": round(most, 2)}))
    mine = put(mine, state="queued", reason=None, started=started, max_usd=round(most, 2), call_id=None)
    remote._commit()
    mine = put(mine, call_id=launch(mine["name"], mine["gpu"].lower(), hours))
    remote._commit()
    return mine


# --- watching and ending ----------------------------------------------------------------------------------------------

def listing(ended) -> list[dict]:
    """Every pending run, with what it has cost so far. `ended(call_id)` tells how a call died, or None while it is fine."""
    runs = []
    for run in records():
        seconds = (datetime.now(timezone.utc) - datetime.fromisoformat(run["started"])).total_seconds() if run.get("started") else 0
        if run["state"] in LIVE and run.get("call_id"):
            why = ended(run["call_id"])
            if why:
                if run["state"] != "preparing":
                    paid(run["run_id"], run["gpu"], seconds)
                run = put(run, state="failed", reason=why[:200])
        elif run["state"] == "preparing" and seconds > PREPARE_S:
            run = put(run, state="failed", reason="Modal never got round to preparing it")
        runs.append(run)
    for run in runs:
        if run["state"] == "waiting" and run.get("site"):
            bare = [r for r in runs if r.get("pair") == run["pair"] and r["run_id"] != run["run_id"] and r["name"].startswith("bare-")]
            if bare and all(b["state"] not in LIVE for b in bare):
                run |= {"state": "failed", "reason": f"Its bare run failed: {bare[0].get('reason') or bare[0]['state']}"}
                put(run)
    for run in runs:
        seconds = (datetime.now(timezone.utc) - datetime.fromisoformat(run["started"])).total_seconds() if run.get("started") else 0
        run["elapsed_s"] = round(seconds)
        run["cost_usd"] = round(spend.cost(run["gpu"].lower(), seconds), 2) if run["state"] in ("running", "packing") else run.get("cost_usd")
    return runs


def cancel(run_id: str, stop) -> bool:
    """Stop a run and the bare run started for it, unless another run is waiting for that one."""
    mine = record(run_id)
    if mine is None or mine["state"] not in (*LIVE, "waiting"):
        return False
    others = [r for r in records() if r["run_id"] != run_id and not r.get("for") and r.get("pair") == mine.get("pair") and r["state"] in (*LIVE, "waiting")]
    ending = [mine] + ([] if others else [r for r in records() if r.get("for") == run_id and r["state"] in LIVE])
    for run in ending:
        if run.get("call_id") and run["state"] in LIVE:
            stop(run["call_id"])
        if run["state"] in ("queued", "running", "packing"):
            seconds = (datetime.now(timezone.utc) - datetime.fromisoformat(run["started"])).total_seconds()
            paid(run["run_id"], run["gpu"], seconds)
            run = run | {"cost_usd": round(spend.cost(run["gpu"].lower(), seconds), 2)}
        put(run, state="cancelled", reason="cancelled")
    return True


def forget(run: dict) -> None:
    """Delete everything held for one run. The record goes last, so a cut-off delete can be repeated."""
    name = run["name"]
    if not name.strip("/. ") or name.startswith("_") or "/" in name:
        raise ValueError(f"not deleting {name!r}")
    shutil.rmtree(remote.VOLUME / name, ignore_errors=True)
    (remote.VOLUME / remote.PENDING / f"{run['run_id']}.json").unlink(missing_ok=True)
