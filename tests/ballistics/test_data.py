import shutil

import pytest

from ssim.ballistics.data import DATA_DIR, cartridge_ids, load_cartridge, load_powder
from ssim.ballistics.fit import evaluate, published

CALIBERS = {"9mm-luger", "300-blk", "22-lr", "223-rem", "32-acp", "45-acp", "40-sw", "10mm-auto"}
# Fitted loads still outside 5 % velocity or 10 % pressure, by less than 1 % each. See docs/measurements.md.
KNOWN_MISSES = {
    "9mm-luger": {"147-xtp-auto-max"},
    "300-blk": {"125-super-socom-start", "208-sub-socom-max"},
}


def test_every_planned_caliber_has_a_file():
    assert set(cartridge_ids()) == CALIBERS


@pytest.mark.parametrize("cartridge_id", sorted(CALIBERS))
def test_published_loads_are_reproduced(cartridge_id):
    cartridge = load_cartridge(cartridge_id)
    powders = [load_powder(p) for p in {load.powder_id for load in cartridge.loads.values()}]
    rows = evaluate(published(cartridge, fitted_only=True), powders)
    out = {r.observation.load.id for r in rows if not r.within_limits}
    assert out == KNOWN_MISSES.get(cartridge_id, set())
    assert all(abs(r.velocity_error or 0) < 0.06 and abs(r.pressure_error or 0) < 0.11 for r in rows)


def test_a_number_without_provenance_is_refused(tmp_path):
    shutil.copytree(DATA_DIR / "powders", tmp_path / "powders")
    path = tmp_path / "powders" / "sw-socom.yaml"
    lines = [line for line in path.read_text().splitlines() if not line.startswith("  gamma: {")]
    path.write_text("\n".join(lines))
    with pytest.raises(ValueError, match="gamma has no provenance"):
        load_powder("sw-socom", tmp_path)
