"""The run service, on a folder in place of Modal's volume."""

import json
import subprocess
import sys
import tempfile
from functools import cache
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from ssim.cloud import remote, service, site
from ssim.geometry import plain

KEY = "k" * 40
AUTH = {"authorization": f"Bearer {KEY}"}
SETUP = {"cal": "9mm", "load": "147 gr subsonic", "barrel": 16, "thread": "1/2x28", "threadLen": 12.7, "unit": "mm", "axis": "z", "flip": False,
         "mount": None, "gpu": "H100", "hours": 1, "name": "my can.stl", "material": "ti64_lpbf"}
FACTS = {"name": "my can", "gpu": "H100", "setup": {"cal": "9mm", "load": "147 gr subsonic", "barrel": 16, "thread": "1/2x28", "mount": "Direct thread", "built_in": True}}


class Volume:
    def reload(self): ...
    def commit(self): ...


@pytest.fixture
def modal(tmp_path, monkeypatch):
    monkeypatch.setattr(remote, "VOLUME", tmp_path)
    monkeypatch.setattr(remote, "_commit", lambda: None)
    monkeypatch.setattr(remote, "_call_id", lambda: "prepare-call")
    calls = {"prepared": [], "launched": [], "stopped": [], "dead": {}}

    def launch(name, gpu, hours):
        calls["launched"].append((name, gpu, hours))
        return f"call-{name}"

    client = TestClient(service.api(Volume(), KEY, lambda *a: calls["prepared"].append(a), launch,
                                lambda call: calls["dead"].get(call), calls["stopped"].append,
                                {"contract": 1, "solver": "abc123"}), headers=AUTH)
    calls["begin"] = lambda: site.begin(*calls["prepared"][-1], "abc123", launch, calls["stopped"].append)
    return client, tmp_path, calls


@cache
def stl() -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        return plain.write_stl(Path(tmp) / "can.stl").read_bytes()


def start(client, **changes):
    return client.post("/library/runs", content=json.dumps({"setup": SETUP | changes, "facts": FACTS, "app": {}}).encode() + b"\n" + stl())


def begin(modal, **changes):
    client, _, calls = modal
    r = start(client, **changes)
    assert r.status_code == 200, r.text
    calls["begin"]()
    return r.json()["id"]


def test_a_run_starts_with_the_bare_run_it_needs(modal):
    client, root, calls = modal
    run = begin(modal)
    bare, can = calls["launched"]
    assert bare[0].startswith("bare-") and can == (f"my-can.stl-{run}", "h100", 1)
    assert json.loads((root / can[0] / "run.json").read_text())["material"] == "ti64_lpbf"
    inputs = (root / can[0] / "case.inputs").read_text()
    assert "wall.friction = 1" in inputs and "refine.gap0" in inputs and "bullet.spin = 1" in inputs and "amr.max_grid_iterations = 100" in inputs
    told = site.records()
    assert {r["state"] for r in told} == {"queued"} and not (root / site.INCOMING / f"{run}.stl").exists()
    assert sum(r["max_usd"] for r in told) == pytest.approx(4.735 * (1.25 + 1.0), abs=0.05)

    # The same shot again reuses that bare run.
    begin(modal)
    assert [c[0].split("-")[0] for c in calls["launched"]] == ["bare", "my", "my"]


@pytest.mark.parametrize("gpu", ["H100", "A100"])
@pytest.mark.parametrize("cap", [6, 8, 12, 20])
def test_a_cap_covers_both_runs(modal, gpu, cap):
    client, root, calls = modal
    begin(modal, gpu=gpu, hours=3, max_usd=cap)
    (_, _, bare), (_, _, can) = calls["launched"]
    assert 0.4 <= bare <= site.BARE_HOURS and 0.3 < can <= site.MAX_HOURS
    assert sum(r["max_usd"] for r in site.records()) <= cap + 0.01

    # With the bare run there already, the can gets all of it.
    again = begin(modal, gpu=gpu, hours=3, max_usd=cap)
    assert calls["launched"][-1][2] > can or can == site.MAX_HOURS
    assert site.record(again)["max_usd"] <= cap + 0.01


def test_a_bare_run_from_the_command_line_is_reused(modal):
    client, root, calls = modal
    begin(modal)
    bare = root / calls["launched"][0][0]
    info = json.loads((bare / "run.json").read_text())
    del info["pair"]
    (bare / "run.json").write_text(json.dumps(info | {"status": "done"}))
    record = root / remote.PENDING / f"{info['run_id']}.json"
    record.write_text(json.dumps({"run_id": info["run_id"], "name": bare.name, "gpu": "H100", "state": "running", "max_usd": 7.0}))
    begin(modal)
    assert len(calls["launched"]) == 3
    # A bare run of another length doesn't count.
    inputs = bare / "case.inputs"
    inputs.write_text(inputs.read_text().replace("run.stop_time = ", "run.stop_time = 0.002 # "))
    begin(modal)
    assert [c[0].split("-")[0] for c in calls["launched"][3:]] == ["bare", "my"]


@pytest.mark.parametrize("bad", [{"cal": "50 BMG"}, {"hours": 9}, {"hours": True}, {"max_usd": 2}, {"max_usd": "9"}, {"barrel": "16"}, {"mount": "../../etc"}, {"gpu": "B200"}, {"material": "../etc"}])
def test_bad_setups_are_refused(modal, bad):
    client, root, calls = modal
    assert start(client, **bad).status_code == 400 and not calls["prepared"]


def test_cancel_stops_both(modal):
    client, root, calls = modal
    run = begin(modal)
    assert client.post(f"/library/{run}/cancel").status_code == 200
    assert len(calls["stopped"]) == 2
    assert {r["state"] for r in site.records()} == {"cancelled"}


def test_a_dead_container_is_reported(modal):
    client, root, calls = modal
    run = begin(modal)
    calls["dead"][f"call-my-can.stl-{run}"] = "FunctionTimeoutError: too long"
    [told] = client.get("/library").json()["runs"]
    assert told["state"] == "failed" and "too long" in told["reason"]


def test_a_run_that_ran_out_of_time_goes_on(modal):
    client, root, calls = modal
    run = begin(modal)
    site.put(site.record(run), state="stopped", reason="ran out of time")
    assert client.post(f"/library/{run}/resume", json={"hours": 0.5}).status_code == 200
    assert calls["launched"][-1] == (f"my-can.stl-{run}", "h100", 0.5) and site.record(run)["state"] == "queued"


def test_a_failed_launch_leaves_nothing_running(modal):
    client, root, calls = modal
    launched = []

    def launch(name, gpu, hours):
        if launched:
            raise RuntimeError("no GPU")
        launched.append(f"call-{name}")
        return launched[0]

    assert start(client).status_code == 200
    site.begin(*calls["prepared"][-1], "abc123", launch, calls["stopped"].append)
    assert calls["stopped"] == launched and {(r["state"], r["reason"]) for r in site.records()} == {("failed", "no GPU")}


def test_a_failed_resume_can_be_tried_again(modal):
    _, root, calls = modal
    run = begin(modal)
    before = site.put(site.record(run), state="stopped", reason="ran out of time")
    info = (root / before["name"] / "run.json").read_text()

    def launch(*_):
        raise RuntimeError("no GPU")

    with pytest.raises(ValueError, match="no GPU"):
        site.resume(run, 1, launch)
    assert site.record(run) == before and (root / before["name"] / "run.json").read_text() == info


def test_the_service_container_needs_nothing_it_lacks():
    """Its image only has starlette, so importing anything else would stop it from starting."""
    code = """
import sys
for name in ("numpy", "scipy", "trimesh", "yaml", "networkx", "manifold3d"):
    sys.modules[name] = None
from ssim.cloud import service, site, spend
service.api(None, "k" * 40, None, None, None, None, {})
"""
    subprocess.run([sys.executable, "-c", code], check=True)
