"""Fit powder and cartridge parameters to published loads and to measurements.

Everything is fitted in logarithms with a weak prior around the starting value, so
a parameter that the data can't see stays where it was. Later passes raise every
load residual above two sigma to a higher power before least squares sees it, which
keeps the largest error small. Barrel gains come from other ammunition, so they
stay plain least squares.
"""

import csv
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

from ssim.ballistics.data import BarrelGain, Cartridge, Load, PowderFile
from ssim.ballistics.model import Powder, Result, Shot, simulate
from ssim.ballistics.units import FOOT

VELOCITY_SIGMA = 0.02
PRESSURE_SIGMA = 0.04
# BBTI's 16 in to 4 or 5 in velocity ratio varies by 2 to 3 % between rounds of one caliber.
GAIN_SIGMA = 0.03
VELOCITY_LIMIT = 0.05
PRESSURE_LIMIT = 0.10
FAILED = 5.0
STEP = 0.02
LENGTH_PREFIX = "length_in:"


@dataclass(frozen=True)
class Parameter:
    """`owner` is a powder or cartridge id. `sigma` is the width of the prior."""

    owner: str
    field: str
    start: float
    sigma: float
    low: float
    high: float
    log: bool = True

    def to_x(self, value: float) -> float:
        return math.log(value) if self.log else value

    def to_value(self, x: float) -> float:
        return math.exp(x) if self.log else float(x)


@dataclass(frozen=True)
class Observation:
    """One firing to match. Velocities in m/s, pressures in Pa."""

    cartridge: Cartridge
    load: Load
    barrel_length: float
    velocity: float | None = None
    pressure: float | None = None
    trace: tuple[np.ndarray, np.ndarray] | None = None
    velocity_sigma: float = VELOCITY_SIGMA
    gain: BarrelGain | None = None


@dataclass(frozen=True)
class Row:
    observation: Observation
    result: Result

    @property
    def velocity_error(self) -> float | None:
        target = self.observation.velocity
        return None if target is None else self.result.muzzle_velocity / target - 1

    @property
    def pressure_error(self) -> float | None:
        target = self.observation.pressure
        return None if target is None else self.result.peak_pressure / target - 1

    @property
    def gain_error(self) -> float | None:
        gain = self.observation.gain
        return None if gain is None else barrel_gain(self.result, gain) / gain.ratio - 1

    @property
    def within_limits(self) -> bool:
        v, p = self.velocity_error, self.pressure_error
        return (v is None or abs(v) <= VELOCITY_LIMIT) and (p is None or abs(p) <= PRESSURE_LIMIT)


def barrel_gain(result: Result, gain: BarrelGain) -> float:
    """Velocity ratio between two barrel lengths, read from one shot down the longer one."""
    travel = np.array([gain.barrel, gain.reference]) - result.shot.base_start
    long, short = np.interp(travel, result.travel, result.v)
    return float(long / short)


@dataclass(frozen=True)
class Fit:
    values: dict[tuple[str, str], float]
    rows: list[Row]


POWDER_FIELDS: dict[str, Callable[[Powder, float], Powder]] = {
    "rate_at_100MPa_per_s": lambda p, v: replace(p, rate=v),
    "deterrence": lambda p, v: replace(p, deterrence=v),
    "grain_taper": lambda p, v: replace(p, taper=v),
    "pressure_exponent": lambda p, v: replace(p, exponent=v),
}
CARTRIDGE_FIELDS: dict[str, Callable[[Shot, float], Shot]] = {
    "heat_loss_factor": lambda s, v: s.with_(heat=replace(s.heat, factor=v)),
    "engraving_pressure_MPa": lambda s, v: s.with_(resistance=replace(s.resistance, engraving=v * 1e6)),
    "burn_rate_multiplier": lambda s, v: s.with_(powder=replace(s.powder, rate=s.powder.rate * v)),
    "bore_friction_MPa": lambda s, v: s.with_(resistance=replace(s.resistance, bore=v * 1e6)),
}


def default_parameters(cartridges: Sequence[Cartridge], powders: Sequence[PowderFile]) -> list[Parameter]:
    parameters = []
    users = {p.powder.id: {c.id for c in cartridges for load in c.loads.values() if load.powder_id == p.powder.id}
             for p in powders}
    for item in powders:
        p = item.powder
        parameters += [
            Parameter(p.id, "rate_at_100MPa_per_s", p.rate, 1.0, 50, 50000),
            Parameter(p.id, "deterrence", p.deterrence, 2.0, 0.0, 10.0, log=False),
            Parameter(p.id, "grain_taper", p.taper, 0.15, 0.05, 1.2, log=False),
            Parameter(p.id, "pressure_exponent", p.exponent, 0.15, 0.6, 1.2),
        ]
    for c in cartridges:
        parameters += [
            Parameter(c.id, "heat_loss_factor", c.heat.factor, 0.3, 0.2, 4),
            Parameter(c.id, "engraving_pressure_MPa", c.resistance.engraving / 1e6, 0.4, 2, 120),
            Parameter(c.id, "bore_friction_MPa", c.resistance.bore / 1e6, 0.4, 0.3, 30),
        ]
        if any(len(shared) > 1 and c.id in shared for shared in users.values()):
            parameters.append(Parameter(c.id, "burn_rate_multiplier", c.burn_rate_multiplier, 0.15, 0.5, 2))
        for bullet in {load.bullet.id: load.bullet for load in c.loads.values()}.values():
            if bullet.length_estimated:
                length = bullet.length_m / 0.0254
                parameters.append(
                    Parameter(c.id, LENGTH_PREFIX + bullet.id, length, 0.015, 0.95 * length, 1.05 * length)
                )
    return parameters


def published(cartridge: Cartridge, fitted_only: bool = False) -> list[Observation]:
    loads = [
        Observation(cartridge, load, load.test_barrel, load.velocity, load.pressure)
        for load in cartridge.loads.values()
        if load.fitted or not fitted_only
    ]
    gains = [Observation(cartridge, cartridge.load(g.load_id), g.barrel, gain=g) for g in cartridge.gains]
    return loads + gains


def _shot(o: Observation, powders: dict[str, Powder], values: dict[tuple[str, str], float]) -> Shot:
    powder = powders[o.load.powder_id]
    for field, change in POWDER_FIELDS.items():
        if (powder.id, field) in values:
            powder = change(powder, values[powder.id, field])
    cartridge = o.cartridge
    if (cartridge.id, "burn_rate_multiplier") in values:
        cartridge = replace(cartridge, burn_rate_multiplier=1.0)
    load = o.load
    length = values.get((cartridge.id, LENGTH_PREFIX + load.bullet.id))
    if length is not None:
        load = replace(load, bullet=replace(load.bullet, length_m=length * 0.0254))
    shot = cartridge.shot(load, powder, barrel_length=o.barrel_length)
    for field, change in CARTRIDGE_FIELDS.items():
        if (o.cartridge.id, field) in values:
            shot = change(shot, values[o.cartridge.id, field])
    return shot


def _trace_residuals(result: Result, trace: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    """Compare against a measured pressure trace, aligned on the peak."""
    t, p = trace
    peak = p.max()
    aligned = t - t[p.argmax()] + result.t[result.breech_pressure.argmax()]
    model = np.interp(aligned, result.t, result.breech_pressure, left=0.0, right=0.0)
    inside = (aligned >= 0) & (aligned <= result.t[-1]) & (p > 0.05 * peak)
    if not inside.any():
        raise ValueError("the pressure trace doesn't overlap the shot")
    return (model[inside] - p[inside]) / peak / (PRESSURE_SIGMA * math.sqrt(inside.sum()))


def fit(observations: Sequence[Observation], powders: Sequence[PowderFile], parameters: Sequence[Parameter]) -> Fit:
    base = {p.powder.id: p.powder for p in powders}
    start = np.array([p.to_x(p.start) for p in parameters])
    sigma = np.array([p.sigma for p in parameters])
    low = (np.array([p.to_x(p.low) for p in parameters]) - start) / sigma
    high = (np.array([p.to_x(p.high) for p in parameters]) - start) / sigma

    def values(u: np.ndarray) -> dict[tuple[str, str], float]:
        """`u` counts prior widths away from the start."""
        return {(p.owner, p.field): p.to_value(v) for p, v in zip(parameters, start + sigma * u, strict=True)}

    cache: dict[Shot, Result | None] = {}

    def run(shot: Shot) -> Result | None:
        if shot not in cache:
            try:
                cache[shot] = simulate(shot, rtol=1e-6, max_step=2e-5)
            except ValueError:
                cache[shot] = None
        return cache[shot]

    def residuals(u: np.ndarray, power: int) -> np.ndarray:
        out, gains = [], []
        current = values(u)
        for o in observations:
            wanted = (o.velocity is not None) + (o.pressure is not None) + (o.trace is not None)
            result = run(_shot(o, base, current))
            if result is None:
                out += [FAILED / VELOCITY_SIGMA] * wanted
                gains += [FAILED / GAIN_SIGMA] * (o.gain is not None)
                continue
            if o.velocity is not None:
                out.append(math.log(result.muzzle_velocity / o.velocity) / o.velocity_sigma)
            if o.pressure is not None:
                out.append(math.log(result.peak_pressure / o.pressure) / PRESSURE_SIGMA)
            if o.gain is not None:
                gains.append(math.log(barrel_gain(result, o.gain) / o.gain.ratio) / GAIN_SIGMA)
            if o.trace is not None:
                rms = _trace_residuals(result, o.trace)
                out.append(float(np.sqrt((rms**2).sum())))
        misfit = np.array(out)
        # Small misfits stay linear, or the prior would win over data that fit well.
        return np.concatenate([misfit * np.maximum(1.0, np.abs(misfit / 2) ** (power - 1)), gains, u])

    def jacobian(u: np.ndarray, power: int) -> np.ndarray:
        # SciPy's own step is relative to u, so it vanishes at the start, where u is 0.
        columns = []
        for i in range(len(u)):
            up, down = u.copy(), u.copy()
            up[i], down[i] = min(u[i] + STEP, high[i]), max(u[i] - STEP, low[i])
            columns.append((residuals(up, power) - residuals(down, power)) / (up[i] - down[i]))
        return np.array(columns).T

    u = np.zeros(len(parameters))
    for power in (1, 2, 4):
        u = least_squares(residuals, u, jac=jacobian, bounds=(low, high), args=(power,), xtol=1e-4, ftol=1e-4).x
    best = values(u)
    rows = [Row(o, simulate(_shot(o, base, best))) for o in observations]
    return Fit(best, rows)


def evaluate(observations: Sequence[Observation], powders: Sequence[PowderFile]) -> list[Row]:
    base = {p.powder.id: p.powder for p in powders}
    return [Row(o, simulate(_shot(o, base, {}))) for o in observations]


def read_chronograph(path: Path) -> list[tuple[str, float, float, float]]:
    """Rows of `load_id, barrel_length_in, velocity_fps`, one per shot.

    Returns one `(load id, barrel length, mean velocity, relative sigma)` per string.
    """
    strings: dict[tuple[str, float], list[float]] = {}
    with path.open(newline="") as file:
        for row in csv.DictReader(file):
            key = row["load_id"].strip(), float(row["barrel_length_in"]) * 0.0254
            strings.setdefault(key, []).append(float(row["velocity_fps"]) * FOOT)
    out = []
    for (load_id, barrel), shots in strings.items():
        mean = float(np.mean(shots))
        spread = float(np.std(shots, ddof=1)) / math.sqrt(len(shots)) / mean if len(shots) > 1 else VELOCITY_SIGMA
        out.append((load_id, barrel, mean, max(spread, 0.003)))
    return out


def read_trace(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Rows of `t_s, pressure_Pa`: absolute chamber pressure, any time origin."""
    with path.open(newline="") as file:
        rows = [(float(r["t_s"]), float(r["pressure_Pa"])) for r in csv.DictReader(file)]
    if len(rows) < 3:
        raise ValueError(f"{path.name} needs at least 3 samples")
    t, p = np.array(rows).T
    if np.any(np.diff(t) <= 0):
        raise ValueError(f"{path.name}: t_s must increase")
    return t, p


def _replace(text: str, field: str, value: float, where: str) -> str:
    text, count = re.subn(rf"(?m)^(\s+{re.escape(field)}: )[-+0-9.eE]+$", rf"\g<1>{value:.4g}", text)
    if count != 1:
        raise ValueError(f"{where}: expected one {field} line, found {count}")
    return text


def write_values(path: Path, values: dict[str, float]) -> None:
    """Replace fitted numbers in a data file and leave everything else alone."""
    text = path.read_text()
    for field, value in values.items():
        if field.startswith(LENGTH_PREFIX):
            bullet = field.removeprefix(LENGTH_PREFIX)
            block = re.search(rf"(?m)^  {re.escape(bullet)}:\n(?:    .*\n)+", text)
            if block is None:
                raise ValueError(f"{path.name}: no bullet {bullet}")
            changed = _replace(block.group(0), "length_in", value, f"{path.name} {bullet}")
            text = text[: block.start()] + changed + text[block.end():]
        else:
            text = _replace(text, field, value, path.name)
    path.write_text(text)
