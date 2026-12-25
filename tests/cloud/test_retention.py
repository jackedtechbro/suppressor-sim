import json
from types import SimpleNamespace

import pytest

from ssim.cloud import app, case, commands, history, remote


class Volume:
    """A Modal volume kept in a folder."""

    def __init__(self, root):
        self.root, self.cut = root, False

    def iterdir(self, path, recursive):
        base = self.root / path.strip("/")
        if not base.exists():
            raise FileNotFoundError(path)
        found = base.rglob("*") if recursive else base.iterdir()
        return [SimpleNamespace(path=str(f.relative_to(self.root)), size=f.stat().st_size, type=SimpleNamespace(name="FILE" if f.is_file() else "DIRECTORY"))
                for f in sorted(found)]

    def read_file(self, path):
        data = (self.root / path.strip("/")).read_bytes()
        yield data[:-1] + b"?" if self.cut and path.endswith("probes.csv") else data

    def remove_file(self, path, recursive):
        import shutil
        shutil.rmtree(self.root / path)

    reload = commit = lambda self: None


@pytest.fixture
def modal(tmp_path, monkeypatch):
    volume = Volume(tmp_path / "volume")
    monkeypatch.setenv(history.FOLDER_ENV, str(tmp_path / "library"))
    monkeypatch.setattr(app, "volume", volume)
    monkeypatch.setattr(commands, "RUNS", tmp_path / "runs")
    return volume


def put(modal, name, status="done", clear=True):
    """A run on Modal that has ended but isn't downloaded."""
    folder, saved = commands.RUNS / name, modal.root / name / "out"
    saved.mkdir(parents=True)
    for f in ("probes.csv", "log.txt"):
        (saved / f).write_text(f"{name} {f}")
    (saved.parent / remote.HASHES).write_text(json.dumps({f.name: remote.sha256(f) for f in saved.iterdir()}))
    folder.mkdir(parents=True)
    case.save(folder, {"run_id": f"id-{name}", "name": name, "mode": "kit", "status": status, "gpu": "H100", "started": "2026-12-24T12:00:00+00:00",
                       "wall_s": 60, "cost_usd": 0.1, "reason": None if status == "done" else "NaN in the solution"} | ({"clear_modal": True} if clear else {}))


def fake_finish(run_dir, runs):
    out = history.folder() / "a.ssim"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("packed")
    return [{"name": run_dir.name, "file": str(out), "sha256": remote.sha256(out), "note": None}]


def pull(name):
    return commands._pull(SimpleNamespace(id=name))


@pytest.mark.parametrize("clear", [True, False])
def test_modal_is_cleared_after_a_checked_download(modal, monkeypatch, clear):
    put(modal, "can", clear=clear)
    monkeypatch.setattr(history, "finish", fake_finish)
    pull("can")
    assert (modal.root / "can").exists() != clear


def test_bad_download_keeps_modal_and_can_be_retried(modal, monkeypatch):
    put(modal, "can")
    monkeypatch.setattr(history, "finish", fake_finish)
    modal.cut = True
    with pytest.raises(ValueError, match="didn't download correctly"):
        pull("can")
    assert (modal.root / "can").exists()
    modal.cut = False
    pull("can")
    assert not (modal.root / "can").exists()


def test_unpacked_run_stays(modal):
    put(modal, "can")
    pull("can")
    assert (modal.root / "can").exists()


def test_failed_run_stays_until_its_reason_is_listed(modal, capsys):
    put(modal, "bad", "failed")
    put(modal, "timed-out", "stopped")
    commands._runs(SimpleNamespace(json=True, all=False))
    assert (modal.root / "bad").exists()
    capsys.readouterr()
    commands._runs(SimpleNamespace(json=False, all=False))
    assert "NaN in the solution" in capsys.readouterr().out
    assert not (modal.root / "bad").exists() and (modal.root / "timed-out").exists()


def test_solve_writes_hashes_of_its_results(tmp_path, monkeypatch):
    solver = tmp_path / "solver.sh"
    solver.write_text("#!/bin/sh\necho 1 > out/probes.csv\necho done: 1 steps\n")
    solver.chmod(0o755)
    monkeypatch.setattr(remote, "VOLUME", tmp_path / "volume")
    monkeypatch.setattr(remote, "SCRATCH", tmp_path / "scratch")
    monkeypatch.setattr(remote, "binary", lambda gpu: solver)
    monkeypatch.setattr(remote, "_volume", lambda: Volume(tmp_path / "volume"))
    (tmp_path / "volume/a").mkdir(parents=True)
    assert remote.solve("a", False, 60, [])["status"] == "done"
    saved = tmp_path / "volume/a"
    hashes = json.loads((saved / remote.HASHES).read_text())
    assert set(hashes) == {"probes.csv", "log.txt"} and all(remote.sha256(saved / "out" / f) == h for f, h in hashes.items())
