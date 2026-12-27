"""The contract folder other programs copy has to match the code it describes."""

import json

import pytest

from ssim import contract
from ssim.cloud import site
from ssim.geometry import plain


def test_folder_is_up_to_date():
    for name, text in contract.files().items():
        assert (contract.OUT / name).read_text() == text, f"{name} is out of date; run `ssim contract`"


def test_every_load_and_thread_is_covered():
    data = json.loads((contract.OUT / "data.json").read_text())
    assert {cal: v["loads"] for cal, v in data["loads"].items()} == {cal: list(v[1]) for cal, v in site.LOADS.items()}
    threads = {t["id"] for t in data["threads"]}
    assert all({m["barrel_thread"], m["can_thread"]} <= threads for m in data["mounts"])


@pytest.mark.parametrize("name", plain.NAMES)
def test_chambers_are_up_to_date(name, tmp_path):
    want, got = json.loads((contract.OUT / f"chambers/{name}.json").read_text()), plain.prepared(tmp_path, name).geometry
    assert want["muzzle_z_mm"] == got["muzzle_z_mm"] and len(want["chamber_passages"]) == len(got["chamber_passages"])
    for a, b in zip(want["chambers"], got["chambers"], strict=True):
        assert a["id"] == b["id"] and a["open_to"] == b["open_to"] and a["volume_mm3"] == pytest.approx(b["volume_mm3"], rel=0.01)
