"""The contract folder other programs copy has to match the code it describes."""

import json

from ssim import contract
from ssim.cloud import site


def test_folder_is_up_to_date():
    for name, text in contract.files().items():
        assert (contract.OUT / name).read_text() == text, f"{name} is out of date; run `ssim contract`"


def test_every_load_and_thread_is_covered():
    data = json.loads((contract.OUT / "data.json").read_text())
    assert {cal: v["loads"] for cal, v in data["loads"].items()} == {cal: list(v[1]) for cal, v in site.LOADS.items()}
    threads = {t["id"] for t in data["threads"]}
    assert all({m["barrel_thread"], m["can_thread"]} <= threads for m in data["mounts"])
