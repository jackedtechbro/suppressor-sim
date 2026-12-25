import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

from ssim.cloud import history

_spec = importlib.util.spec_from_file_location("pack_runs", Path(__file__).parents[1] / "results/test_pack.py")
_made = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_made)

GRID = """geometry.prob_lo = -0.5 -0.5 -0.4
geometry.prob_hi = 0.5 0.5 0.6
amr.n_cell = 32 32 32
refine.zones = far{can}
refine.far.level = {far}
refine.can.level = 5
"""


def add_run(runs, name, can, far=3, commit="aaa", **options):
    path = _made.make_run(runs / name, can, 1e3 if can else 1e4, **options)
    with open(path / "case.inputs", "a") as f:
        f.write(GRID.format(can=" can" if can else "", far=far))
    info = json.loads((path / "run.json").read_text()) | {"run_id": f"id-{name}", "solver_commit": commit}
    (path / "run.json").write_text(json.dumps(info))
    return path


@pytest.fixture
def runs(tmp_path, monkeypatch):
    monkeypatch.setenv(history.FOLDER_ENV, str(tmp_path / "library"))
    return tmp_path / "runs"


def test_can_run_waits_for_its_bare_run_then_packs(runs):
    can = add_run(runs, "can", True)
    add_run(runs, "other-load", False, load="124")
    add_run(runs, "other-grid", False, far=2)
    [entry] = history.finish(can, runs)
    assert entry["file"] is None and entry["note"] == history.NO_BARE

    _, entry = history.finish(add_run(runs, "bare", False), runs)
    assert entry["id"] == "id-can" and entry["bare"] == "id-bare" and entry["note"] is None
    manifest = json.loads(zipfile.ZipFile(entry["file"]).read("manifest.json"))
    assert manifest["run_id"] == "id-can"
    assert history.find("can") == history.find("id-can") == entry


def test_same_solver_version_wins(runs):
    can = add_run(runs, "can", True)
    add_run(runs, "same", False)
    add_run(runs, "newer", False, commit="bbb")
    assert history.pack_run(can, runs)["bare"] == "id-same"


def test_import_gives_old_runs_an_id_and_keeps_history(runs):
    path = add_run(runs, "old", False)
    info = json.loads((path / "run.json").read_text())
    del info["run_id"]
    (path / "run.json").write_text(json.dumps(info))
    history.import_all(runs)
    [entry] = history.read()
    assert entry["id"] == json.loads((path / "run.json").read_text())["run_id"] and entry["can"] is None
    history.import_all(runs / "gone")
    assert history.read() == [entry]


def test_run_in_progress_has_its_setup(runs):
    path = add_run(runs, "live", True)
    (path / "out/probes.csv").unlink()
    (path / "run.json").write_text(json.dumps(json.loads((path / "run.json").read_text()) | {"status": "running"}))
    entry = history.save(path)
    assert entry["status"] == "running" and entry["can"] and entry["setup"]["load"] == "147 gr subsonic"
