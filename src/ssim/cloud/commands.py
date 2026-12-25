"""`ssim run`, `ssim runs`, `ssim fetch`, `ssim stop` and `ssim spend`"""

import argparse
import contextlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RUNS = ROOT / "runs"
FIELDS = "field_"


def register(subparsers) -> None:
    p = subparsers.add_parser("run", help="run a solver case on a Modal GPU", description=(
        "Upload a case, run it on Modal, and bring the results back to runs/<name>. The run goes on if this command stops; "
        "`ssim fetch` picks it up. Options after -- go to solver/tools/make_case.py."))
    p.add_argument("case", type=Path, nargs="?", help="geometry folder, or a solver .inputs file; leave out with --resume")
    p.add_argument("options", nargs="*", metavar="-- CASE OPTIONS", help="e.g. -- --mode bullet --handoff <handoff.json> --gap-cells 4")
    p.add_argument("--modal", action="store_true", required=True, help="run on Modal, which costs money")
    p.add_argument("--gpu", choices=("h100", "a100", "cpu"), default="h100", help="cpu is for checking the GPU build")
    p.add_argument("--name", help="run name; default: the case's name and the time")
    p.add_argument("--max-hours", type=float, default=6, help="stop with a checkpoint after this long (default 6)")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="extra solver input")
    p.add_argument("--resume", metavar="NAME", help="continue a stopped run from its checkpoint")
    p.add_argument("--detach", action="store_true", help="return as soon as it has started")
    p.set_defaults(run=_run)

    p = subparsers.add_parser("fetch", help="wait for a Modal run and download its results")
    p.add_argument("name")
    p.add_argument("--fields", choices=("yes", "no"), default="yes", help="3D output around the can, which `ssim pack` needs")
    p.add_argument("--now", action="store_true", help="download what there is so far, without waiting")
    p.set_defaults(run=_fetch)

    p = subparsers.add_parser("stop", help="cancel a Modal run; it can be resumed until `ssim runs` has listed it")
    p.add_argument("name")
    p.set_defaults(run=_stop)

    p = subparsers.add_parser("runs", help="runs in progress and past runs", description=(
        "List runs in progress and past runs. The list and the .ssim files are kept on this machine, "
        "in ~/SilentLab/runs or the folder in SILENTLAB_RUNS."))
    p.add_argument("--all", action="store_true", help="every past run, not only the newest 15")
    p.add_argument("--json", action="store_true", help="print the list as JSON")
    p.set_defaults(run=_runs)
    actions = p.add_subparsers(dest="action")
    a = actions.add_parser("pull", help="collect a finished run, or retry a download that failed")
    a.add_argument("id", help="run id or name")
    a.set_defaults(run=_pull)
    a = actions.add_parser("cancel", help="stop a run in progress")
    a.add_argument("id", help="run id or name")
    a.set_defaults(run=_cancel)

    p = subparsers.add_parser("spend", help="estimated Modal spend so far")
    p.set_defaults(run=_spend)


def _open_runs() -> list[tuple[str, dict]]:
    from ssim.cloud import case

    found = [(f.parent.name, case.load(f.parent)) for f in RUNS.glob("*/run.json")]
    return [(name, run) for name, run in found if run["status"] == "running"]


def _run(args) -> int:
    if args.resume and (RUNS / args.resume / "run.json").exists():
        # A checkpoint only fits the solver that wrote it. Set before the app module reads it.
        started_with = json.loads((RUNS / args.resume / "run.json").read_text()).get("solver_commit")
        os.environ.setdefault("SSIM_SOLVER_REF", started_with or "HEAD")
    from ssim.cloud import app, case, history, spend

    if bool(args.resume) == bool(args.case):
        raise ValueError("give a case, or --resume NAME")
    if not 0 < args.max_hours <= app.MAX_HOURS:
        raise ValueError(f"--max-hours must be between 0 and {app.MAX_HOURS}")
    gpu = args.gpu != "cpu"
    most = spend.check(args.gpu, args.max_hours + app.GRACE_S / 3600, sum(run["max_usd"] for _, run in _open_runs()))
    if args.resume:
        name, folder = args.resume, RUNS / args.resume
        run = case.load(folder)
        if run["status"] == "running":
            raise ValueError(f"{name} is still running")
        if run["status"] == "done":
            raise ValueError(f"{name} has already finished")
        if run.get("off_modal"):
            raise ValueError(f"{name} can't be resumed: its data is no longer on Modal")
    else:
        name = args.name or f"{args.case.resolve().stem}-{datetime.now():%m%d-%H%M%S}"
        if not re.fullmatch(r"[\w.-]+", name):
            raise ValueError("--name can hold letters, digits, dots, dashes and underscores")
        folder = RUNS / name
        inputs = case.prepare(args.case, folder, args.options, args.set, gpu)
        run = {"name": name, "mode": "bullet" if "bullet.handoff" in inputs else "kit", "wall_s": 0, "cost_usd": 0,
               "run_id": history.new_id(), "case": args.case.resolve().stem, "clear_modal": True}
        with app.volume.batch_upload() as batch:
            batch.put_directory(str(folder), f"/{name}")
    call = app.launch("solve", args.gpu, args.max_hours, name, gpu, args.max_hours * 3600, args.set if args.resume else [])
    run |= {"gpu": args.gpu.upper(), "started": datetime.now(timezone.utc).isoformat(timespec="seconds"), "status": "running",
            "call_id": call.object_id, "solver_commit": app.solver_commit(), "max_usd": round(most, 2)}
    case.save(folder, run)
    history.save(folder)
    print(f"{name}: started on {args.gpu.upper()}, at most {args.max_hours:g} h and ${most:.2f}")
    if args.detach:
        print(f"collect it with: ssim fetch {name}")
        return 0
    return _collect(name, fields=True)


def _fetch(args) -> int:
    if args.now:
        _download(args.name, RUNS / args.name, args.fields == "yes")
        return 0
    return _collect(args.name, args.fields == "yes")


def _collect(name: str, fields: bool) -> int:
    import modal

    from ssim.cloud import case, spend

    folder = RUNS / name
    run = case.load(folder)
    if run["status"] == "running":
        call, waited, running = modal.FunctionCall.from_id(run["call_id"]), time.time(), False
        while True:
            try:
                result = call.get(timeout=60)
                break
            except TimeoutError:
                if time.time() - waited > 600:
                    running = running or _has_started(name, run["started"])
                    print(f"{name}: still running" if running else
                          f"{name}: not started yet. Either Modal has no free GPU or the container fails to start; "
                          f"`modal app logs ssim-{run.get('solver_commit')}` shows which, and `ssim stop` cancels it", flush=True)
                    waited = time.time()
            except KeyboardInterrupt:
                print(f"\n{name} is still running on Modal. Collect it with: ssim fetch {name}")
                return 130
            except Exception as error:
                if not _has_ended(call):
                    raise ValueError(f"lost contact with Modal ({type(error).__name__}), and {name} may still be running. "
                                     f"Collect it with: ssim fetch {name}") from error
                # No timing came back, so charge the longest it can have taken.
                started = datetime.fromisoformat(run["started"])
                result = {"status": "failed", "wall_s": (datetime.now(timezone.utc) - started).total_seconds(),
                          "cell_steps_per_s": None, "device": "", "tail": f"{type(error).__name__}: {error}"}
                break
        now = case.load(folder)
        if now["status"] == "running":
            _finish(folder, run, result)
        else:  # `ssim stop` has already closed it
            run = now
    try:
        _download(name, folder, fields)
    except Exception as error:
        raise ValueError(f"the download of {name} was cut off ({type(error).__name__}). Modal still has it: ssim runs pull {name}") from error
    print(f"{name}: {run['status']}, {run['wall_s'] / 60:.1f} min on {run.get('device') or run['gpu']}, about ${run['cost_usd']:.2f}"
          + (f", {run['cell_steps_per_s']:.3g} cell-steps/s" if run.get("cell_steps_per_s") else ""))
    print(f"spent so far: ${spend.spent():.2f} of ${spend.CAP_USD:.0f}\nresults: {folder}")
    if run["status"] == "stopped":
        print(f"it ran out of time. Continue with: ssim run --modal --resume {name}")
    if fields:
        _check(name, folder)
    _keep(name)
    return 0 if run["status"] == "done" else 1


def _check(name: str, folder: Path) -> None:
    if bad := _bad_files(folder):
        for f in bad:
            (folder / "out" / f).unlink(missing_ok=True)
        raise ValueError(f"{len(bad)} files of {name} didn't download correctly. Modal still has them: ssim runs pull {name}")


def _keep(name: str) -> None:
    """Update the local history, pack what can be packed, and clear what is safely here off Modal."""
    from ssim.cloud import history

    for entry in history.finish(RUNS / name, RUNS):
        if entry["file"]:
            print(f"{entry['name']}: saved {entry['file']}")
        if entry["note"]:
            print(f"{entry['name']}: {entry['note']}")
        # Bare runs have no .ssim, so they stay cached on Modal for pairing.
        if entry["file"] and _intact(RUNS / entry["name"], entry):
            _clear(entry["name"])


def _bad_files(folder: Path) -> list[str] | None:
    """Downloaded files that differ from what the solver wrote; None when Modal gave no hashes."""
    from ssim.cloud.remote import HASHES, sha256

    path = folder / HASHES
    if not path.exists():
        return None
    return [f for f, h in json.loads(path.read_text()).items() if not (folder / "out" / f).exists() or sha256(folder / "out" / f) != h]


def _intact(folder: Path, entry: dict) -> bool:
    from ssim.cloud.remote import sha256

    file = Path(entry["file"])
    return file.exists() and sha256(file) == entry["sha256"] and _bad_files(folder) == []


def _clear(name: str) -> None:
    """Delete a run from Modal. Runs from before this rule have no `clear_modal` and are left alone."""
    import modal

    from ssim.cloud import case
    from ssim.cloud.app import volume

    folder = RUNS / name
    run = case.load(folder)
    if not run.get("clear_modal") or run.get("off_modal"):
        return
    try:
        volume.remove_file(name, recursive=True)
    except (FileNotFoundError, modal.exception.NotFoundError):
        pass
    except Exception as error:
        print(f"{name}: couldn't delete it from Modal ({type(error).__name__}). `ssim runs pull {name}` tries again")
        return
    case.save(folder, run | {"off_modal": True})


def _has_ended(call) -> bool:
    try:
        graph = call.get_call_graph()
    except Exception:
        return False
    return bool(graph) and graph[0].status.name != "PENDING"


def _has_started(name: str, launched: str) -> bool:
    from ssim.cloud.app import volume
    from ssim.cloud.remote import STARTED

    try:
        at = float(b"".join(volume.read_file(f"{name}/{STARTED}")))
    except FileNotFoundError:
        return False
    # A resumed run still has the marker from last time.
    return at >= datetime.fromisoformat(launched).timestamp() - 60


def _reason(result: dict) -> str | None:
    """Why a run ended early, in one line."""
    if result["status"] == "done":
        return None
    if result["status"] != "failed":
        return "cancelled" if result["status"] == "cancelled" else "ran out of time; it can be resumed"
    lines = [line.strip() for line in (result.get("tail") or "").splitlines() if line.strip()]
    told = [line for line in lines if re.search(r"abort|error|exception|killed", line, re.I)]
    return (told or lines or ["no message from the solver"])[0 if told else -1][:200]


def _finish(folder: Path, run: dict, result: dict) -> None:
    from ssim.cloud import case, spend

    gpu, seconds = run["gpu"].lower(), result["wall_s"]
    run |= {"status": result["status"], "wall_s": round(run["wall_s"] + seconds, 1),
            "cost_usd": round(run["cost_usd"] + spend.cost(gpu, seconds), 2),
            "cell_steps_per_s": result.get("cell_steps_per_s"), "device": result.get("device"),
            "reason": _reason(result), "finished": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    case.save(folder, run)
    spend.record(run["name"], gpu, seconds, result["status"])
    if result.get("tail"):
        print(result["tail"])


def _download(name: str, folder: Path, fields: bool) -> None:
    import modal

    from ssim.cloud.app import volume
    from ssim.cloud.remote import HASHES

    try:
        entries = list(volume.iterdir(f"/{name}/out", recursive=False))
    except (FileNotFoundError, modal.exception.NotFoundError):
        print(f"{name}: no results on Modal")
        return
    with contextlib.suppress(FileNotFoundError, modal.exception.NotFoundError):
        (folder / HASHES).write_bytes(b"".join(volume.read_file(f"{name}/{HASHES}")))
    for entry in entries:
        file = Path(entry.path).name
        target = folder / "out" / file
        if not entry.type.name == "FILE" or (not fields and file.startswith(FIELDS)):
            continue
        _save(entry, target)


def _save(entry, target: Path) -> None:
    from ssim.cloud.app import volume

    if target.exists() and target.stat().st_size == entry.size and target.suffix == ".bin":
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with open(part, "wb") as f:
        for chunk in volume.read_file(entry.path):
            f.write(chunk)
    part.rename(target)


def _runs(args) -> int:
    from ssim.cloud import history

    history.import_all(RUNS)
    entries = history.read()
    active = [e | _progress(e) for e in entries if e["status"] == "running"]
    past = [e for e in entries if e["status"] != "running"]
    if args.json:
        print(json.dumps({"active": active, "past": past}, indent=2))
        return 0
    print("In progress" if active else "Nothing in progress")
    for e in active:
        at = f"{e['t_ms']:.2f} of {e['stop_ms']:g} ms" if e["t_ms"] is not None else "no progress yet"
        print(f"  {e['id']}  {e['name']:32} {e['state']:9} {at:20} {e['elapsed_s'] / 60:4.0f} min  ${e['cost_so_far_usd']:.2f}")
        if e["state"] == "finished":
            print(f"            collect it with: ssim runs pull {e['id']}")
    shown = past if args.all else past[:15]
    print(f"Past runs, {len(shown)} of {len(past)}, in {history.folder()}")
    for e in shown:
        print(f"  {e['id']}  {e['name']:32} {e['status']:9} {(e['gpu'] or ''):5} {(e['wall_s'] or 0) / 60:4.0f} min  "
              f"${e['cost_usd'] or 0:5.2f}  {Path(e['file']).name if e['file'] else e.get('reason') or e['note'] or ''}")
    for e in shown:
        # A failed or cancelled run stays on Modal only until its reason has been seen.
        if e["status"] in ("failed", "cancelled") and (RUNS / e["name"] / "run.json").exists():
            _clear(e["name"])
    return 0


def _progress(entry: dict) -> dict:
    """What Modal knows about a run in progress. Its log reaches the volume every two minutes."""
    import modal

    from ssim.cloud import case, spend
    from ssim.cloud.app import volume

    name, run = entry["name"], case.load(RUNS / entry["name"])
    elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(run["started"])).total_seconds()
    try:
        modal.FunctionCall.from_id(run["call_id"]).get(timeout=0)
        state = "finished"
    except TimeoutError:
        state = "running" if _has_started(name, run["started"]) else "waiting"
    except Exception as error:
        state = "unknown" if isinstance(error, (ConnectionError, modal.exception.ConnectionError)) else "finished"
    try:
        log = b"".join(volume.read_file(f"{name}/out/log.txt")).decode(errors="replace")
    except Exception:
        log = ""
    times = re.findall(r"^step \d+ t (\S+) ms", log, re.M)
    stop = case.read_inputs(RUNS / name / "case.inputs").get("run.stop_time")
    return {"state": state, "t_ms": float(times[-1]) if times else None, "stop_ms": float(stop) * 1e3 if stop else None,
            "elapsed_s": round(elapsed), "cost_so_far_usd": round(run["cost_usd"] + spend.cost(run["gpu"].lower(), elapsed), 2)}


def _pull(args) -> int:
    from ssim.cloud import case, history

    history.import_all(RUNS)
    entry = history.find(args.id)
    name, folder = entry["name"], RUNS / entry["name"]
    if entry["status"] == "running":
        if _progress(entry)["state"] != "finished":
            raise ValueError(f"{name} is still running")
        return _collect(name, fields=True)
    if (folder / "run.json").exists() and case.load(folder).get("run_id") != entry["id"]:
        raise ValueError(f"{folder} now holds a different run")
    _download_all(name, folder)
    if not (folder / "run.json").exists():
        case.save(folder, {"run_id": entry["id"], "case": entry["can"], **{k: entry[k] for k in history.KEPT}})
    _check(name, folder)
    _keep(name)
    return 0


def _download_all(name: str, folder: Path) -> None:
    """A run's inputs and results, without its checkpoint."""
    import modal

    from ssim.cloud.app import volume

    try:
        entries = [e for e in volume.iterdir(f"/{name}", recursive=True) if e.type.name == "FILE" and "/checkpoint" not in e.path]
    except (FileNotFoundError, modal.exception.NotFoundError):
        raise ValueError(f"Modal no longer has {name}") from None
    for entry in entries:
        _save(entry, folder / Path(entry.path.lstrip("/")).relative_to(name))


def _cancel(args) -> int:
    from ssim.cloud import history

    history.import_all(RUNS)
    return _stop(argparse.Namespace(name=history.find(args.id)["name"]))


def _stop(args) -> int:
    import modal

    from ssim.cloud import case, history

    folder = RUNS / args.name
    run = case.load(folder)
    if run["status"] != "running":
        raise ValueError(f"{args.name} isn't running")
    modal.FunctionCall.from_id(run["call_id"]).cancel(terminate_containers=True)
    seconds = (datetime.now(timezone.utc) - datetime.fromisoformat(run["started"])).total_seconds()
    _finish(folder, run, {"status": "cancelled", "wall_s": seconds})
    history.save(folder)
    print(f"{args.name}: cancelled, about ${run['cost_usd']:.2f}")
    return 0


def _spend(args) -> int:
    from ssim.cloud import spend

    held = _open_runs()
    print(f"spent about ${spend.spent():.2f} of ${spend.CAP_USD:.0f}")
    for name, run in held:
        print(f"running: {name} on {run['gpu']}, at most ${run['max_usd']:.2f} more")
    return 0
