import pytest

from ssim.cloud import case, remote, spend
from ssim.cloud.app import ROOT

BARE = ROOT / "examples/geometry/bare"


def test_case_folder_has_no_outside_paths(tmp_path):
    p = case.prepare(BARE, tmp_path / "run", ["--stop", "0.001"], ["run.cfl=0.3"], gpu=True)
    assert p["solid.stl"] == "geometry/barrel.stl" and p["run.out"] == "out" and p["run.cfl"] == "0.3"
    assert case.read_inputs(tmp_path / "run/case.inputs") == p
    assert (tmp_path / "run/geometry/geometry.json").exists()
    assert str(ROOT) not in (tmp_path / "run/case.inputs").read_text()


def test_inputs_file_keeps_its_grid(tmp_path):
    source = tmp_path / "a.inputs"
    source.write_text("amr.grid_eff = 0.95 # note\nsolid.stl = examples/geometry/bare/barrel.stl\n")
    assert case.prepare(source, tmp_path / "run", [], [], gpu=True)["amr.grid_eff"] == "0.95"


def test_bad_case_leaves_nothing_behind(tmp_path):
    with pytest.raises(ValueError):
        case.prepare(BARE, tmp_path / "run", [], ["nonsense"], gpu=True)
    assert not (tmp_path / "run").exists()


def test_ledger_and_cap(tmp_path):
    ledger = tmp_path / "spend.md"
    assert spend.spent(ledger) == 0
    spend.record("a", "h100", 3600, "done", ledger)
    spend.record("b", "a100", 1800, "stopped", ledger)
    assert spend.spent(ledger) == pytest.approx(spend.rate("h100") + spend.rate("a100") / 2, abs=0.01)
    assert spend.check("h100", 10, 0, ledger) == pytest.approx(10 * spend.rate("h100"))
    with pytest.raises(ValueError, match="cap"):
        spend.check("h100", 10, 50, ledger)


def test_sync_replaces_the_checkpoint_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(remote, "_commit", lambda: None)
    out, saved = tmp_path / "out", tmp_path / "saved"
    (out / "checkpoint").mkdir(parents=True)
    for text in ("one", "two"):
        (out / "checkpoint/header").write_text(text)
        (out / "probes.csv").write_text(text)
        remote.sync(out, saved)
        assert (saved / "checkpoint/header").read_text() == (saved / "probes.csv").read_text() == text
    assert not (saved / "checkpoint.new").exists()
