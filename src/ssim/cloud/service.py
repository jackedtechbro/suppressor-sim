"""The run service: starts runs, reports on them and hands over their files. Every call needs its key.

SilentLab's (web.py) and the one in a person's own Modal account (home.py) are both made with `api`.
"""

import hmac
import json
import os
import re
import secrets
import threading
from datetime import datetime, timezone

import modal

from ssim.cloud import library, remote, site
from ssim.cloud.machines import CPU_CORES, GPUS

# Names the app whose `solve` runs the solver.
SOLVER_APP = "SSIM_SOLVER_APP"
MAX_STL = 60 * 1024 * 1024
RUN_ID = r"[0-9a-f]{8}"


def launch(name: str, gpu: str, hours: float) -> str:
    function = modal.Function.from_name(os.environ[SOLVER_APP], "solve").with_options(
        gpu=GPUS[gpu], cpu=CPU_CORES[gpu], timeout=int(hours * 3600) + remote.GRACE_S)
    return function.spawn(name, gpu != "cpu", hours * 3600, []).object_id


def ended(call_id: str) -> str | None:
    """How a call died, or None while it is going or once it returned."""
    try:
        modal.FunctionCall.from_id(call_id).get(timeout=0)
    except (TimeoutError, ConnectionError, modal.exception.ConnectionError):
        return None
    except Exception as error:
        return f"{type(error).__name__}: {error}"
    return None


def stop(call_id: str) -> None:
    modal.FunctionCall.from_id(call_id).cancel(terminate_containers=True)


def checked(setup: dict) -> dict:
    """Only what a run needs, with every value inside its limits."""
    def number(key, low, high, needed=True):
        value = setup.get(key)
        if value is None and not needed:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"{key} must be a number from {low} to {high}")
        return float(value)

    def one_of(key, options):
        if setup.get(key) not in options:
            raise ValueError(f"{key} must be one of {', '.join(map(str, options))}")
        return setup[key]

    cal = one_of("cal", list(site.LOADS))
    mount, name = setup.get("mount"), str(setup.get("name", ""))
    if mount is not None and not re.fullmatch(r"generic:[\w./-]{1,20}:[\w./-]{1,20}|[a-z0-9-]{1,60}", str(mount)):
        raise ValueError("this adapter can't be simulated yet")
    material = setup.get("material")
    if material is not None and not re.fullmatch(r"[a-z0-9_]{1,30}", str(material)):
        raise ValueError("unknown material")
    if not re.fullmatch(r"[\w./-]{1,20}", str(setup.get("thread", ""))):
        raise ValueError("unknown barrel thread")
    return {"cal": cal, "load": one_of("load", list(site.LOADS[cal][1])), "barrel": number("barrel", 2, 30), "thread": setup["thread"],
            "threadLen": number("threadLen", 5, 30), "unit": one_of("unit", ["mm", "in", "m"]), "axis": one_of("axis", ["x", "y", "z"]),
            "flip": bool(setup.get("flip")), "mount": mount, "tilt": number("tilt", 0, 10, False), "runout": number("runout", 0, 10, False),
            "material": material, "gpu": one_of("gpu", ["H100", "A100"]), "hours": number("hours", site.MIN_HOURS, site.MAX_HOURS),
            "max_usd": number("max_usd", site.MIN_CAP, 100, False),
            "name": re.sub(r"[^\w.-]+", "-", name)[:80].strip("-.") or "can"}


def api(volume, key: str, prepare, launch, ended, stop, about: dict | None = None):
    """The ASGI app, on a volume mounted at remote.VOLUME.

    `about` tells an app which version this is. With it, this also keeps the history (library.py), for people who have no SilentLab site.
    """
    from starlette.middleware import Middleware
    from starlette.middleware.cors import CORSMiddleware
    from starlette.applications import Starlette
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import FileResponse, JSONResponse
    from starlette.routing import Route

    # One container serves everything, so this keeps two calls from changing the same record.
    lock = threading.Lock()

    def answer(body, status: int = 200) -> JSONResponse:
        return JSONResponse(body, status, {"Cache-Control": "no-store"})

    def guarded(work, body=False):
        async def handle(request):
            given = request.headers.get("authorization", "").removeprefix("Bearer ")
            if not key or not hmac.compare_digest(given.encode(), key.encode()):
                return answer({"error": "Not allowed"}, 401)
            told = None
            if body:
                try:
                    told = await request.json()
                    if not isinstance(told, dict):
                        raise ValueError
                except ValueError:
                    return answer({"error": "Send a JSON object"}, 400)

            def run():
                with lock:
                    volume.reload()
                    return work(request.path_params.get("run_id"), told) if body else work(request.path_params.get("run_id"))
            try:
                return await run_in_threadpool(run)
            except LookupError as error:
                return answer({"error": str(error)}, 404)
            except ValueError as error:
                return answer({"error": str(error)}, 400)
        return handle

    def received(limit, work):
        """A call that brings a whole file"""
        async def handle(request):
            given = request.headers.get("authorization", "").removeprefix("Bearer ")
            if not key or not hmac.compare_digest(given.encode(), key.encode()):
                return answer({"error": "Not allowed"}, 401)
            data = bytearray()
            async for chunk in request.stream():
                data += chunk
                if len(data) > limit:
                    return answer({"error": "The file is too large"}, 413)

            def run():
                with lock:
                    volume.reload()
                    body = work(bytes(data))
                    volume.commit()
                    return answer(body)
            try:
                return await run_in_threadpool(run)
            except ValueError as error:
                return answer({"error": str(error)}, 400)
        return handle

    def runs(_):
        found = [{k: v for k, v in r.items() if k not in ("key", "call_id")} for r in site.listing(ended)]
        volume.commit()
        return answer({"runs": found})

    async def upload(request):
        given = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not key or not hmac.compare_digest(given.encode(), key.encode()):
            return answer({"error": "Not allowed"}, 401)
        path, size = remote.VOLUME / site.INCOMING / f"{request.path_params['run_id']}.stl", 0
        path.parent.mkdir(exist_ok=True)
        with open(path, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_STL:
                    break
                f.write(chunk)
        if size > MAX_STL:
            path.unlink()
            return answer({"error": "The STL is too large"}, 413)
        volume.commit()
        return answer({"size": size})

    def begin(run_id, setup):
        site.put({"run_id": run_id, "name": f"{setup['name']}-{run_id}", "case": setup["name"], "gpu": setup["gpu"], "site": True,
                  "started": datetime.now(timezone.utc).isoformat(timespec="seconds")}, state="preparing")
        volume.commit()
        prepare(run_id, setup)

    def start(run_id, told):
        setup = checked(told)
        if site.record(run_id):
            return answer({"state": site.record(run_id)["state"]})
        if not (remote.VOLUME / site.INCOMING / f"{run_id}.stl").exists():
            raise ValueError("Send the STL first")
        begin(run_id, setup)
        return answer({"state": "preparing"}, 202)

    def carry_on(run_id, told):
        hours = told.get("hours")
        if not isinstance(hours, (int, float)) or not site.MIN_HOURS <= hours <= site.MAX_HOURS:
            raise ValueError(f"hours must be from {site.MIN_HOURS} to {site.MAX_HOURS}")
        return answer({"state": site.resume(run_id, hours, launch)["state"]}, 202)

    def cancel(run_id):
        found = site.cancel(run_id, stop)
        volume.commit()
        return answer({"cancelled": found}, 200 if found else 404)

    def result(run_id):
        run = site.record(run_id)
        if run is None:
            return answer({"error": "No such run"}, 404)
        if run["state"] != "ready":
            return answer({"error": f"This run is not ready: {run.get('reason') or run['state']}"}, 409)
        return FileResponse(remote.VOLUME / run["name"] / remote.RESULT, media_type="application/x-ssim", headers={"Cache-Control": "no-store"})

    def confirm(run_id, told):
        """The site has the file. A run started on the Mac stays until the Mac has its raw output too."""
        run = site.record(run_id)
        if run is None:
            return answer({"error": "No such run"}, 404)
        if run["state"] != "ready" or (told.get("size"), told.get("sha256")) != (run["size"], run["sha256"]):
            return answer({"error": "That is not the file Modal has. Nothing was deleted"}, 409)
        if run.get("site") or run.get("collected"):
            site.forget(run)
        else:
            site.put(run, stored=True)
        volume.commit()
        return answer({"stored": run_id})

    def forget(run_id):
        run = site.record(run_id)
        if run and run["state"] in (*site.LIVE, "waiting", "ready"):
            raise ValueError("This run hasn't ended")
        if run and run.get("site"):
            site.forget(run)
            volume.commit()
        return answer({"deleted": run_id})

    # The history

    def saved(change):
        def work(run_id, *told):
            change(run_id, *told)
            volume.commit()
            return answer({"id": run_id})
        return work

    def listed(_):
        found = library.history(ended)
        volume.commit()
        return answer(found)

    def launched(data):
        """The STL behind one line of JSON that says what to do with it"""
        line, found, stl = data.partition(b"\n")
        try:
            told = json.loads(line) if found else None
            setup, facts = told["setup"], told["facts"]
            if not isinstance(told["app"], dict) or not isinstance(facts, dict):
                raise TypeError
        except (KeyError, TypeError, ValueError):
            raise ValueError("Send the setup and the STL") from None
        setup, run_id = checked(setup), secrets.token_hex(4)
        try:
            library.add(run_id, told, stl)
        except (KeyError, TypeError):
            raise ValueError("Send the setup and the STL") from None
        path = remote.VOLUME / site.INCOMING / f"{run_id}.stl"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(stl)
        begin(run_id, setup)
        return {"id": run_id}

    def stopped(run_id):
        library.need(run_id)
        if not site.cancel(run_id, stop):
            raise ValueError("This run has already ended")

    def resumed(run_id, told):
        run = library.need(run_id)
        if library.solver_of(run_id) != about["solver"]:
            raise ValueError("The simulator was updated since this run started, so it can't go on. Start it again")
        carry_on(run_id, told)
        library.put(run, state="queued", reason=None)

    def served(which, kind):
        return guarded(lambda run_id: FileResponse(which(run_id), media_type=kind, headers={"Cache-Control": "no-store"}))

    from starlette.convertors import Convertor, register_url_convertor

    class RunId(Convertor):
        regex = RUN_ID

        def convert(self, value):
            return value

        def to_string(self, value):
            return value

    register_url_convertor("run", RunId())
    one, kept = "/runs/{run_id:run}", "/library/{run_id}"
    history = [] if about is None else [
        Route("/version", guarded(lambda _: answer(about))), Route("/library", guarded(listed)),
        Route("/library/runs", received(MAX_STL + 65536, launched), methods=["POST"]),
        Route("/library/files", received(library.MAX_FILE, lambda data: {"id": library.keep(data)}), methods=["PUT"]),
        Route("/library/readings/{run_id:int}", guarded(saved(library.unread)), methods=["DELETE"]),
        Route(f"{kept}/file", served(library.file, "application/x-ssim")), Route(f"{kept}/can", served(lambda i: library.watched(i, library.CAN), "model/stl")),
        Route(f"{kept}/setup", served(lambda i: library.watched(i, library.SETUP), "application/json")),
        Route(f"{kept}/cancel", guarded(saved(stopped)), methods=["POST"]), Route(f"{kept}/resume", guarded(saved(resumed), True), methods=["POST"]),
        Route(f"{kept}/readings", guarded(saved(library.read), True), methods=["POST"]), Route(kept, guarded(saved(library.remove)), methods=["DELETE"]),
    ]
    # Any page may call: without the key it gets nothing, and there are no cookies to borrow.
    cors = [] if about is None else [Middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "PUT", "POST", "DELETE"], allow_headers=["authorization", "content-type"], max_age=86400)]
    return Starlette(middleware=cors, routes=[*history, 
        Route("/runs", guarded(runs)), Route(f"{one}/can.stl", upload, methods=["PUT"]), Route(one, guarded(start, True), methods=["POST"]),
        Route(one, guarded(forget), methods=["DELETE"]), Route(f"{one}/cancel", guarded(cancel), methods=["POST"]),
        Route(f"{one}/resume", guarded(carry_on, True), methods=["POST"]),
        Route(f"{one}/result.ssim", guarded(result)), Route(f"{one}/confirm", guarded(confirm, True), methods=["POST"]),
    ])
