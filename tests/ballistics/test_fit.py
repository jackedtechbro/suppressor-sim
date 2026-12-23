from dataclasses import replace

import pytest

from ssim.ballistics.data import load_cartridge, load_powder
from ssim.ballistics.fit import Observation, Parameter, fit, read_chronograph, read_trace, write_values
from ssim.ballistics.model import simulate

BARREL = 0.4064


@pytest.fixture(scope="module")
def truth():
    """A 9mm load whose powder burns 20 % faster than the file says."""
    cartridge = load_cartridge("9mm-luger")
    load = cartridge.load("124-xtp-ultimate-max")
    powder = load_powder(load.powder_id)
    fast = replace(powder.powder, rate=powder.powder.rate * 1.2)
    return cartridge, load, powder, simulate(cartridge.shot(load, fast, barrel_length=BARREL))


def rate_parameter(powder):
    return Parameter(powder.powder.id, "rate_at_100MPa_per_s", powder.powder.rate, 1.0, 50, 50000)


def test_fit_recovers_the_burn_rate_from_a_pressure_trace(truth, tmp_path):
    cartridge, load, powder, result = truth
    path = tmp_path / "trace.csv"
    rows = "\n".join(f"{t + 0.003},{p}" for t, p in zip(result.t, result.breech_pressure, strict=True))
    path.write_text("t_s,pressure_Pa\n" + rows + "\n")
    observation = Observation(cartridge, load, BARREL, trace=read_trace(path))
    parameter = rate_parameter(powder)
    found = fit([observation], [powder], [parameter]).values[parameter.owner, parameter.field]
    assert found == pytest.approx(1.2 * powder.powder.rate, rel=0.02)


def test_chronograph_strings_are_averaged_per_load_and_barrel(tmp_path):
    path = tmp_path / "chrono.csv"
    path.write_text("load_id,barrel_length_in,velocity_fps\na,16,1000\na,16,1020\nb,4,900\n")
    (a, b) = read_chronograph(path)
    assert a[0] == "a" and a[1] == pytest.approx(0.4064) and a[2] == pytest.approx(1010 * 0.3048)
    assert b[2] == pytest.approx(900 * 0.3048)


def test_a_trace_must_run_forward(tmp_path):
    path = tmp_path / "trace.csv"
    path.write_text("t_s,pressure_Pa\n0,1\n2,5\n1,3\n")
    with pytest.raises(ValueError, match="must increase"):
        read_trace(path)


def test_written_values_only_touch_their_own_lines(tmp_path):
    source = load_cartridge("9mm-luger").path
    path = tmp_path / source.name
    path.write_text(source.read_text())
    write_values(path, {"bore_friction_MPa": 7.5, "length_in:xtp-124": 0.5555})
    before, after = source.read_text().splitlines(), path.read_text().splitlines()
    changed = [new for old, new in zip(before, after, strict=True) if old != new]
    assert changed == ["  bore_friction_MPa: 7.5", "    length_in: 0.5555"]
