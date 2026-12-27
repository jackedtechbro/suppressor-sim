"""The run service, on a folder in place of Modal's volume."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from ssim.cloud import remote, service, site

RUN, KEY = "0a1b2c3d", "k" * 40
AUTH = {"authorization": f"Bearer {KEY}"}
SETUP = {"cal": "9mm", "load": "147 gr subsonic", "barrel": 16, "thread": "1/2x28", "threadLen": 12.7, "unit": "mm", "axis": "z", "flip": False,
         "mount": None, "gpu": "H100", "hours": 1, "name": "my can.stl", "material": "ti64_lpbf"}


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
                                lambda call: calls["dead"].get(call), calls["stopped"].append), headers=AUTH)
    calls["begin"] = lambda: site.begin(*calls["prepared"][-1], "abc123", launch)
    return client, tmp_path, calls


def put(root, **record):
    (root / remote.PENDING).mkdir(exist_ok=True)
    (root / remote.PENDING / f"{RUN}.json").write_text(json.dumps({"run_id": RUN, "name": "can", "gpu": "H100"} | record))


def ready(root, **record):
    (root / "can").mkdir()
    file = root / "can" / remote.RESULT
    file.write_bytes(b"packed")
    good = {"size": 6, "sha256": remote.sha256(file)}
    put(root, state="ready", **good, **record)
    return good


@pytest.mark.parametrize("key", ["", "wrong", KEY[:-1]])
def test_every_call_needs_the_key(modal, key):
    client, root, _ = modal
    good = ready(root, site=True)
    client.headers["authorization"] = f"Bearer {key}"
    calls = [client.get("/runs"), client.put(f"/runs/{RUN}/can.stl", content=b"x"), client.post(f"/runs/{RUN}", json=SETUP), client.delete(f"/runs/{RUN}"),
             client.post(f"/runs/{RUN}/cancel"), client.post(f"/runs/{RUN}/resume", json={"hours": 1}), client.get(f"/runs/{RUN}/result.ssim"),
             client.post(f"/runs/{RUN}/confirm", json=good)]
    assert {r.status_code for r in calls} == {401} and (root / "can").exists()


def test_confirm_deletes_only_on_a_match(modal):
    client, root, _ = modal
    good = ready(root, site=True)
    assert client.get(f"/runs/{RUN}/result.ssim").content == b"packed"
    for bad in (good | {"size": 7}, good | {"sha256": "0" * 64}):
        assert client.post(f"/runs/{RUN}/confirm", json=bad).status_code == 409
    assert (root / "can").exists()
    assert client.post(f"/runs/{RUN}/confirm", json=good).status_code == 200
    assert not (root / "can").exists() and client.get(f"/runs/{RUN}/result.ssim").status_code == 404


def test_a_run_from_the_mac_stays_until_the_mac_has_it(modal):
    client, root, _ = modal
    good = ready(root)
    client.post(f"/runs/{RUN}/confirm", json=good)
    assert (root / "can").exists() and site.record(RUN)["stored"]
    put(root, **(site.record(RUN) | {"collected": True}))
    client.post(f"/runs/{RUN}/confirm", json=good)
    assert not (root / "can").exists()


def begin(modal, run=RUN, **changes):
    client, _, calls = modal
    stl = (Path(__file__).parents[2] / "examples/geometry/traditional/can.stl").read_bytes()
    assert client.put(f"/runs/{run}/can.stl", content=stl).status_code == 200
    r = client.post(f"/runs/{run}", json=SETUP | changes)
    assert r.status_code == 202, r.text
    calls["begin"]()


def test_a_run_starts_with_the_bare_run_it_needs(modal):
    client, root, calls = modal
    begin(modal)
    bare, can = calls["launched"]
    assert bare[0].startswith("bare-") and can == (f"my-can.stl-{RUN}", "h100", 1)
    assert json.loads((root / can[0] / "run.json").read_text())["material"] == "ti64_lpbf"
    inputs = (root / can[0] / "case.inputs").read_text()
    assert "wall.friction = 1" in inputs and "refine.gap0" in inputs and "bullet.spin = 1" in inputs and "amr.max_grid_iterations = 100" in inputs
    told = client.get("/runs").json()
    assert {r["state"] for r in told["runs"]} == {"queued"} and not (root / site.INCOMING / f"{RUN}.stl").exists()
    assert sum(r["max_usd"] for r in told["runs"]) == pytest.approx(4.735 * (1.25 + 1.0), abs=0.05)

    # The same shot again reuses that bare run.
    begin(modal, "11111111")
    assert [c[0].split("-")[0] for c in calls["launched"]] == ["bare", "my", "my"]


@pytest.mark.parametrize("gpu", ["H100", "A100"])
@pytest.mark.parametrize("cap", [6, 8, 12, 20])
def test_a_cap_covers_both_runs(modal, gpu, cap):
    client, root, calls = modal
    begin(modal, gpu=gpu, hours=3, max_usd=cap)
    (_, _, bare), (_, _, can) = calls["launched"]
    assert 0.4 <= bare <= site.BARE_HOURS and 0.3 < can <= site.MAX_HOURS
    assert sum(r["max_usd"] for r in client.get("/runs").json()["runs"]) <= cap + 0.01

    # With the bare run there already, the can gets all of it.
    begin(modal, "11111111", gpu=gpu, hours=3, max_usd=cap)
    assert calls["launched"][-1][2] > can or can == site.MAX_HOURS
    assert site.record("11111111")["max_usd"] <= cap + 0.01


def test_a_bare_run_from_the_command_line_is_reused(modal):
    client, root, calls = modal
    begin(modal)
    bare = root / calls["launched"][0][0]
    info = json.loads((bare / "run.json").read_text())
    del info["pair"]
    (bare / "run.json").write_text(json.dumps(info | {"status": "done"}))
    record = root / remote.PENDING / f"{info['run_id']}.json"
    record.write_text(json.dumps({"run_id": info["run_id"], "name": bare.name, "gpu": "H100", "state": "running", "max_usd": 7.0}))
    begin(modal, "11111111")
    assert len(calls["launched"]) == 3
    # A bare run of another length doesn't count.
    inputs = bare / "case.inputs"
    inputs.write_text(inputs.read_text().replace("run.stop_time = ", "run.stop_time = 0.002 # "))
    begin(modal, "22222222")
    assert [c[0].split("-")[0] for c in calls["launched"][3:]] == ["bare", "my"]


@pytest.mark.parametrize("bad", [{"cal": "50 BMG"}, {"hours": 9}, {"hours": True}, {"max_usd": 2}, {"max_usd": "9"}, {"barrel": "16"}, {"mount": "../../etc"}, {"gpu": "B200"}, {"material": "../etc"}])
def test_bad_setups_are_refused(modal, bad):
    client, root, calls = modal
    client.put(f"/runs/{RUN}/can.stl", content=b"x")
    assert client.post(f"/runs/{RUN}", json=SETUP | bad).status_code == 400 and not calls["prepared"]


def test_cancel_stops_both(modal):
    client, root, calls = modal
    begin(modal)
    assert client.post(f"/runs/{RUN}/cancel").json() == {"cancelled": True}
    assert len(calls["stopped"]) == 2
    assert {r["state"] for r in client.get("/runs").json()["runs"]} == {"cancelled"}
    assert client.delete(f"/runs/{RUN}").status_code == 200 and site.record(RUN) is None


def test_a_dead_container_is_reported(modal):
    client, root, calls = modal
    begin(modal)
    calls["dead"][f"call-my-can.stl-{RUN}"] = "FunctionTimeoutError: too long"
    states = {r["run_id"]: r for r in client.get("/runs").json()["runs"]}
    assert states[RUN]["state"] == "failed" and "too long" in states[RUN]["reason"]


def test_a_run_that_ran_out_of_time_goes_on(modal):
    client, root, calls = modal
    begin(modal)
    put(root, **(site.record(RUN) | {"state": "stopped", "reason": "ran out of time"}))
    assert client.post(f"/runs/{RUN}/resume", json={"hours": 0.5}).status_code == 202
    assert calls["launched"][-1] == (f"my-can.stl-{RUN}", "h100", 0.5) and site.record(RUN)["state"] == "queued"


def test_the_service_container_needs_nothing_it_lacks():
    """Its image only has starlette, so importing anything else would stop it from starting."""
    code = """
import sys
for name in ("numpy", "scipy", "trimesh", "yaml", "networkx", "manifold3d"):
    sys.modules[name] = None
from ssim.cloud import service, site, spend
service.api(None, "k" * 40, None, None, None, None)
"""
    subprocess.run([sys.executable, "-c", code], check=True)
