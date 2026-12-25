"""The part that runs inside a Modal container. Needs only the standard library and numpy."""

import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path("/repo")
VOLUME_NAME = "ssim-runs"
VOLUME = Path("/runs")
SCRATCH = Path("/tmp/work")
SYNC_S = 120
STARTED = "started"
HASHES = "hashes.json"
SPEED = re.compile(r"wall (\S+) s, (\S+) cell-steps/s")


def binary(gpu: bool) -> Path:
    return REPO / "solver" / ("build-cuda" if gpu else "build-cpu") / "ssim_solver"


def sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _volume():
    import modal

    return modal.Volume.from_name(VOLUME_NAME, version=2)


def _commit() -> None:
    _volume().commit()


def _header(folder: Path) -> bytes:
    try:
        return (folder / "checkpoint/header").read_bytes()
    except FileNotFoundError:
        return b""


def sync(out: Path, saved: Path) -> None:
    """Copy new results to the volume. The checkpoint goes first: it needs CSVs at least as long as it remembers."""
    saved.mkdir(parents=True, exist_ok=True)
    head = _header(out)
    if head and head != _header(saved):
        fresh = saved / "checkpoint.new"
        shutil.rmtree(fresh, ignore_errors=True)
        try:
            shutil.copytree(out / "checkpoint", fresh)
        except (FileNotFoundError, shutil.Error):
            head = b""
        if head and _header(out) == head:
            shutil.rmtree(saved / "checkpoint", ignore_errors=True)
            fresh.rename(saved / "checkpoint")
        else:
            shutil.rmtree(fresh, ignore_errors=True)
    for f in out.iterdir():
        kept = saved / f.name
        if f.is_file() and (f.suffix != ".bin" or not kept.exists() or kept.stat().st_size != f.stat().st_size):
            shutil.copyfile(f, kept)
    _commit()


def solve(run_id: str, gpu: bool, wall_limit_s: float, extra: list[str]) -> dict:
    """Run one case from the volume, resuming from its checkpoint when it has one."""
    case, scratch = VOLUME / run_id, SCRATCH / run_id
    saved, out = case / "out", scratch / "out"
    # A container kept warm from an earlier run doesn't see newer uploads.
    _volume().reload()
    (case / STARTED).write_text(str(time.time()))
    _commit()
    shutil.rmtree(scratch, ignore_errors=True)
    shutil.copytree(case, scratch)
    # A container that died mid-swap leaves only the new copy.
    if (out / "checkpoint.new").exists():
        if not (out / "checkpoint").exists() and _header_complete(out / "checkpoint.new"):
            (out / "checkpoint.new").rename(out / "checkpoint")
        else:
            shutil.rmtree(out / "checkpoint.new")
    resume = (out / "checkpoint/header").exists()
    out.mkdir(exist_ok=True)

    env = os.environ | {"OMP_NUM_THREADS": os.environ.get("SSIM_THREADS", "8")}
    command = [str(binary(gpu)), "case.inputs", "run.out=out", f"run.wall_limit_s={wall_limit_s}", *extra]
    if resume:
        command.append("run.restart=1")
    started = time.time()
    with open(out / "log.txt", "a" if resume else "w") as log:
        process = subprocess.Popen(command, cwd=scratch, env=env, text=True, bufsize=1,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

        def stop(*_):
            process.kill()
            raise KeyboardInterrupt

        with contextlib.suppress(ValueError):  # not the main thread
            signal.signal(signal.SIGTERM, stop)
        last, tail, speed = time.time(), [], None
        try:
            for line in process.stdout:
                log.write(line)
                print(line, end="", flush=True)
                tail = [*tail[-29:], line]
                if m := SPEED.search(line):
                    speed = float(m[2])
                if time.time() - last > SYNC_S:
                    log.flush()
                    sync(out, saved)
                    last = time.time()
            code = process.wait()
        finally:
            process.kill()
            log.flush()
            sync(out, saved)
    text = "".join(tail)
    status = "failed" if code else "stopped" if "STOPPED EARLY" in text else "done"
    if status == "done":
        shutil.rmtree(saved / "checkpoint", ignore_errors=True)
    result = {"status": status, "exit_code": code, "resumed": resume, "wall_s": round(time.time() - started, 1),
              "cell_steps_per_s": speed, "device": device() if gpu else "cpu", "tail": text[-3000:] if code else ""}
    # Lets the download be checked before the run is deleted from the volume.
    (case / HASHES).write_text(json.dumps({f.name: sha256(f) for f in sorted(out.iterdir()) if f.is_file()}))
    (case / "result.json").write_text(json.dumps(result, indent=2))
    _commit()
    return result


def _header_complete(folder: Path) -> bool:
    # The header is written first, so the last level's data is the better sign.
    return (folder / "header").exists() and any(folder.glob("U*_H"))


def device() -> str:
    r = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.used", "--format=csv,noheader"],
                       capture_output=True, text=True)
    return r.stdout.strip()


def solver_tests(names: list[str], gpu: bool, run_id: str) -> dict:
    """The solver's own test script, with its outputs kept on the volume for comparing builds."""
    build = REPO / "solver/build"
    build.unlink(missing_ok=True)
    build.symlink_to(binary(gpu).parent)
    started = time.time()
    r = subprocess.run([sys.executable, "solver/tests/run_tests.py", *names], cwd=REPO, capture_output=True, text=True)
    print(r.stdout, r.stderr)
    target = VOLUME / run_id / "out"
    shutil.rmtree(target, ignore_errors=True)
    if (REPO / "solver/runs/tests").exists():
        shutil.copytree(REPO / "solver/runs/tests", target, ignore=shutil.ignore_patterns("checkpoint*"))
    _commit()
    return {"status": "done" if r.returncode == 0 else "failed", "wall_s": round(time.time() - started, 1),
            "device": device() if gpu else "cpu", "tail": (r.stdout + r.stderr)[-6000:]}
