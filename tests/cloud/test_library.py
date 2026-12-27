"""The history GunCAD Bench uses, on a folder in place of Modal's volume."""

import io
import json
import zipfile

import pytest
from starlette.testclient import TestClient

from ssim.cloud import library, remote, service, site
from ssim.results.pack import FORMAT

KEY = "k" * 40
SETUP = {"cal": "9mm", "load": "147 gr subsonic", "barrel": 16, "thread": "1/2x28", "threadLen": 12.7, "unit": "mm", "axis": "z", "flip": False,
         "mount": None, "gpu": "H100", "hours": 1, "name": "my can"}
FACTS = {"name": "my can", "gpu": "H100", "setup": {"cal": "9mm", "load": "147 gr subsonic", "barrel": 16, "thread": "1/2x28", "mount": "Direct thread", "built_in": True}}
READING = {"place": "m1", "weight": "A", "what": "can", "shots": [131.2, 132], "note": "calm"}


def results(run_id="72455f36"):
    """A results file with only what the history reads"""
    side = lambda level: {"front_dB": "15.3 dB", "side_dB": "24.3 dB", "spl_1m_dBA": level, "spl_ear_dBA": level + 5}
    manifest = {"format": FORMAT, "run_id": run_id, "name": "Plain", "started": "2026-12-26T02:47:34.000Z", "sample_data": False,
                "can": {"file": "can/plain.stl", "can_thread": "1/2x28", "built_in": True}, "setup": SETUP | {"mount": {"name": "Direct thread"}},
                "results": {"can": side(130.0) | {"cost_usd": 2.7}, "bare": side(150.0)}, "solver": {"mode": "bullet"}}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(zipfile.ZipInfo("manifest.json"), json.dumps(manifest))
    return out.getvalue()


class Volume:
    def reload(self): ...
    def commit(self): ...


@pytest.fixture
def modal(tmp_path, monkeypatch):
    monkeypatch.setattr(remote, "VOLUME", tmp_path)
    monkeypatch.setattr(remote, "_commit", lambda: None)
    calls = {"prepared": [], "launched": [], "stopped": [], "dead": {}}

    def launch(name, gpu, hours):
        calls["launched"].append((name, gpu, hours))
        return "again"

    app = service.api(Volume(), KEY, lambda *a: calls["prepared"].append(a), launch, lambda call: calls["dead"].get(call), calls["stopped"].append, {"contract": 1, "solver": "abc"})
    return TestClient(app, headers={"authorization": f"Bearer {KEY}"}), tmp_path, calls


def start(client, setup=SETUP, facts=FACTS):
    return client.post("/library/runs", content=json.dumps({"setup": setup, "facts": facts, "app": {"setup": {"cal": "9mm"}}}).encode() + b"\nSTL\nbytes")


def only(client):
    [run] = client.get("/library").json()["runs"]
    return run


def test_every_call_needs_the_key(modal):
    client, *_ = modal
    paths = [("GET", p) for p in ("/version", "/library", "/library/a/file", "/library/a/can", "/library/a/setup")] + [("POST", "/library/runs"), ("PUT", "/library/files"), ("DELETE", "/library/a"),
             ("POST", "/library/a/cancel"), ("POST", "/library/a/resume"), ("POST", "/library/a/readings"), ("DELETE", "/library/readings/1")]
    assert {client.request(m, p, headers={"authorization": "Bearer no"}).status_code for m, p in paths} == {401}
    assert client.get("/version").json() == {"contract": 1, "solver": "abc"}


def test_a_browser_may_call_but_only_with_the_key(modal):
    client, *_ = modal
    asked = client.options("/library", headers={"origin": "https://guncadbench.com", "access-control-request-method": "DELETE", "access-control-request-headers": "authorization,content-type"})
    assert asked.status_code == 200 and asked.headers["access-control-allow-origin"] == "*" and "access-control-allow-credentials" not in asked.headers
    refused = client.get("/library", headers={"origin": "https://guncadbench.com", "authorization": "Bearer no"})
    assert refused.status_code == 401 and refused.headers["access-control-allow-origin"] == "*"


def test_a_file_is_kept_read_and_removed(modal):
    client, root, _ = modal
    data = results()
    run_id = client.put("/library/files", content=data).json()["id"]
    run = only(client)
    assert run["id"] == run_id and run["state"] == "saved" and run["size"] == len(data) and float(run["dB"].split()[0]) > 5 and run["levels"]["can"]["m1_A"] < run["levels"]["bare"]["m1_A"]
    assert client.put("/library/files", content=data).json()["id"] == run_id and only(client)
    assert client.get(f"/library/{run_id}/file").content == data
    assert client.post(f"/library/{run_id}/readings", json=READING).status_code == 200
    assert client.post(f"/library/{run_id}/readings", json=READING | {"shots": [20]}).status_code == 400
    [reading] = client.get("/library").json()["readings"]
    assert reading["shots"] == [131.2, 132] and reading["run"] == run_id
    client.delete(f"/library/readings/{reading['id']}")
    assert client.get("/library").json()["readings"] == []
    client.post(f"/library/{run_id}/readings", json=READING)
    assert client.delete(f"/library/{run_id}").status_code == 200
    assert client.get("/library").json() == {"runs": [], "readings": [], "modal": {"connected": True}} and not (root / library.FOLDER / run_id).exists()


@pytest.mark.parametrize("bad", [b"", b"not a zip", results()[:300]])
def test_other_files_are_refused(modal, bad):
    client, *_ = modal
    assert client.put("/library/files", content=bad).status_code == 400 and client.get("/library").json()["runs"] == []


@pytest.mark.parametrize("run_id", ["..", "%2e%2e", "readings.json", "a%2Fb"])
def test_ids_never_leave_the_folder(modal, run_id):
    client, root, _ = modal
    (root / "keep").write_text("x")
    assert client.delete(f"/library/{run_id}").status_code in (400, 404, 405) and (root / "keep").exists()


def test_a_run_from_start_to_its_file(modal):
    client, root, calls = modal
    run_id = start(client).json()["id"]
    [(prepared, setup)] = calls["prepared"]
    assert prepared == run_id and setup["hours"] == 1 and (root / site.INCOMING / f"{run_id}.stl").read_bytes() == b"STL\nbytes"
    assert only(client)["state"] == "preparing" and only(client)["watchable"]
    assert client.get(f"/library/{run_id}/can").content == b"STL\nbytes" and client.get(f"/library/{run_id}/setup").json() == {"setup": {"cal": "9mm"}}
    assert client.delete(f"/library/{run_id}").status_code == 400
    site.put(site.record(run_id), state="running", t_ms=1.5, stop_ms=7.5)
    assert only(client)["live"]["t_ms"] == 1.5
    name = site.record(run_id)["name"]
    (root / name).mkdir()
    (root / name / remote.RESULT).write_bytes(results(run_id))
    site.put(site.record(run_id), state="ready")
    run = only(client)
    assert run["state"] == "saved" and "live" not in run and not run["watchable"]
    assert client.get(f"/library/{run_id}/file").content == results(run_id) and client.get(f"/library/{run_id}/can").status_code == 404
    assert not (root / name).exists() and site.record(run_id) is None


def test_cancelled_failed_stopped_and_lost(modal):
    client, root, calls = modal
    run_id = start(client).json()["id"]
    assert client.post(f"/library/{run_id}/cancel").status_code == 200
    assert only(client)["state"] == "cancelled" and site.record(run_id) is None
    assert client.post(f"/library/{run_id}/cancel").status_code == 400
    client.delete(f"/library/{run_id}")

    run_id = start(client).json()["id"]
    site.put(site.record(run_id), state="stopped", reason="ran out of time")
    (root / site.record(run_id)["name"]).mkdir()
    (root / site.record(run_id)["name"] / "run.json").write_text('{"solver_commit": "old"}')
    assert only(client)["state"] == "stopped"
    assert client.post(f"/library/{run_id}/resume", json={"hours": 9}).status_code == 400
    assert "updated" in client.post(f"/library/{run_id}/resume", json={"hours": 1}).json()["error"]
    (root / site.record(run_id)["name"] / "run.json").write_text('{"solver_commit": "abc"}')
    assert client.post(f"/library/{run_id}/resume", json={"hours": 1}).status_code == 200 and calls["launched"] and only(client)["state"] == "queued"
    calls["dead"]["again"] = "OutOfMemory: too big"
    assert only(client)["state"] == "failed" and "OutOfMemory" in only(client)["reason"]
    client.delete(f"/library/{run_id}")

    run_id = start(client).json()["id"]
    (root / remote.PENDING / f"{run_id}.json").unlink()
    assert only(client)["state"] == "preparing"
    library.put(library.get(run_id), started="2026-01-01T00:00:00+00:00")
    assert only(client)["reason"] == "Modal has no record of this run"


@pytest.mark.parametrize("change", [{"hours": 99}, {"cal": "50 cal"}, {"mount": "../x"}])
def test_a_bad_setup_starts_nothing(modal, change):
    client, _, calls = modal
    assert start(client, SETUP | change).status_code == 400 and start(client, facts={}).status_code == 400
    assert not calls["prepared"] and client.get("/library").json()["runs"] == []
