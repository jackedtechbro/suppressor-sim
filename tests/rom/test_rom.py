import json
import shutil
from pathlib import Path

import pytest

from ssim.cli import main
from ssim.rom.commands import estimate
from ssim.rom.inputs import can_of

ROOT = Path(__file__).resolve().parents[2]
SETUP = ("9mm-luger", "147-xtp-ultimate-max", 16)
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


@pytest.fixture
def geometry() -> dict:
    plain = json.loads((ROOT / "contract/chambers/plain.json").read_text())
    return can_of(plain) | {"barrel_length_mm": 406.4, "front_z_mm": 160, "od_mm": 40}


def test_runs_the_model_and_marks_it_as_an_estimate(geometry):
    r = estimate(geometry, *SETUP)
    assert r["kind"] == "estimate"
    assert r["blast_dB"] > 0
    assert len(r["trace"]["chambers"]) == len(geometry["chambers"])


def test_the_load_table_agrees_with_a_real_hand_off(geometry):
    handoff = json.loads((ROOT / "data/handoffs/9mm-luger-16in/147-xtp-ultimate-max-50mm/handoff.json").read_text())
    table, exact = estimate(geometry, *SETUP), estimate(geometry, *SETUP, handoff)
    assert table["blast_dB"] == pytest.approx(exact["blast_dB"], abs=0.05)
    assert table["push"] == pytest.approx(exact["push"], abs=0.005)


def test_command_line(geometry, tmp_path, capsys):
    (tmp_path / "geometry.json").write_text(json.dumps(geometry))
    options = ["--cartridge", SETUP[0], "--load", SETUP[1]]
    assert main(["rom", str(tmp_path), *options]) == 0
    assert "ESTIMATE" in capsys.readouterr().out
    assert main(["rom", str(tmp_path), *options, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["push"] == estimate(geometry, *SETUP)["push"]


def test_errors_are_readable(geometry, tmp_path, capsys):
    (tmp_path / "geometry.json").write_text(json.dumps(geometry))
    assert main(["rom", str(tmp_path), "--cartridge", "45-acp", "--load", "230-xtp-ultimate-max"]) == 2
    assert "doesn't fit" in capsys.readouterr().err
    with pytest.raises(ValueError, match="no chambers"):
        can_of({"muzzle_z_mm": 1})
