"""Lumped interior-ballistics model: one gas state, one bullet, a burn law.

The physics follows the lumped-parameter approach described in ARL's IBHVG manual
(ARL-SR-0515): a Noble-Abel gas, Vieille's burn law on the mean pressure, a
Lagrange or Pidduck-Kent gradient, a bore-resistance profile and convective heat
loss into a thin steel shell.
"""

import math
from dataclasses import dataclass, replace

import numpy as np
from scipy.integrate import solve_ivp

from ssim.ballistics.bullet import Bullet
from ssim.ballistics.gradient import Gradient, make_gradient
from ssim.ballistics.units import GAS_CONSTANT, MPA, P_AMBIENT

RATE_REFERENCE_PRESSURE = 100 * MPA

AIR_GAMMA = 1.4
AIR_R = 287.05
AIR_T = 293.15


@dataclass(frozen=True)
class Powder:
    """Burn law `d psi/dt = rate * (P / 100 MPa)^exponent * (1 + deterrence * psi) * (1 - psi)^taper`.

    `psi` is the burnt mass fraction. `taper` is the grain shape: 0 for a long
    tube or thin flake, 1/2 for a cord, 2/3 for a sphere. `deterrence` makes the
    burn speed up as it gets through the coated outer layer.
    """

    id: str
    impetus: float
    flame_temperature: float
    covolume: float
    gamma: float
    solid_density: float
    rate: float
    exponent: float
    deterrence: float
    taper: float

    @property
    def gas_constant(self) -> float:
        return self.impetus / self.flame_temperature

    @property
    def molar_mass(self) -> float:
        return GAS_CONSTANT / self.gas_constant

    def burn_rate(self, burnt: float, pressure: float) -> float:
        if burnt >= 1 or pressure <= 0:
            return 0.0
        speed = self.rate * (pressure / RATE_REFERENCE_PRESSURE) ** self.exponent
        return speed * (1 + self.deterrence * burnt) * (1 - burnt) ** self.taper


@dataclass(frozen=True)
class Resistance:
    """Resistance as a pressure on the bore area.

    It climbs from `start` to `engraving` over the engraving length, then falls
    to `bore` over the same length again.
    """

    start: float
    engraving: float
    engraving_length: float
    bore: float

    def __call__(self, travel: float) -> float:
        s = travel / self.engraving_length
        if s < 1:
            return self.start + (self.engraving - self.start) * s
        if s < 2:
            return self.engraving + (self.bore - self.engraving) * (s - 1)
        return self.bore


@dataclass(frozen=True)
class HeatLoss:
    """Convective loss with Nordheim's friction factor, times `factor`, which is fitted.

    The model and the numbers below are IBHVG2's (BRL-TR-2829; defaults in ARL-SR-0515). The gas is taken to move
    at half the bullet's speed, its mean in the Lagrange gradient.
    """

    factor: float = 1.0
    shell_thickness: float = 0.000102
    shell_heat_capacity: float = 461.8 * 7861.0
    wall_temperature: float = 293.0
    free_convection: float = 11.348


@dataclass(frozen=True)
class Shot:
    """Everything one firing needs, in SI."""

    bullet: Bullet
    powder: Powder
    charge: float
    chamber_volume: float
    base_start: float
    barrel_length: float
    bore_area: float
    resistance: Resistance
    heat: HeatLoss
    primer_gas: float
    gradient: str = "lagrange"
    air_resistance: bool = True

    @property
    def travel(self) -> float:
        return self.barrel_length - self.base_start

    def with_(self, **changes) -> "Shot":
        return replace(self, **changes)


@dataclass(frozen=True)
class Result:
    shot: Shot
    gradient: Gradient
    t: np.ndarray
    travel: np.ndarray
    v: np.ndarray
    mean_pressure: np.ndarray
    base_pressure: np.ndarray
    breech_pressure: np.ndarray
    temperature: np.ndarray
    burnt: np.ndarray
    heat_lost: np.ndarray
    friction_work: np.ndarray

    @property
    def x_base(self) -> np.ndarray:
        """Base position measured from the muzzle, as in the hand-off."""
        return self.travel - self.shot.travel

    @property
    def muzzle_velocity(self) -> float:
        return float(self.v[-1])

    @property
    def peak_pressure(self) -> float:
        return float(self.breech_pressure.max())

    @property
    def chemical_energy(self) -> float:
        p = self.shot.powder
        return (self.shot.charge + self.shot.primer_gas) * p.impetus / (p.gamma - 1)

    def gas_mass(self, i: int) -> float:
        return self.shot.primer_gas + self.shot.charge * float(self.burnt[i])


def piston_pressure(v: float) -> float:
    """Pressure on a piston pushing still air at speed `v`, behind its shock."""
    if v <= 0:
        return P_AMBIENT
    mach = v / math.sqrt(AIR_GAMMA * AIR_R * AIR_T)
    k = (AIR_GAMMA + 1) / 4 * mach
    shock = k + math.sqrt(1 + k * k)
    return P_AMBIENT * (1 + 2 * AIR_GAMMA / (AIR_GAMMA + 1) * (shock**2 - 1))


class _System:
    """State: travel, velocity, burnt mass fraction, heat lost, friction work."""

    def __init__(self, shot: Shot) -> None:
        self.shot = shot
        powder = shot.powder
        self.moved = shot.charge + shot.primer_gas
        self.gradient = make_gradient(shot.gradient, self.moved / shot.bullet.mass_kg, powder.gamma)
        self.bore_diameter = math.sqrt(4 * shot.bore_area / math.pi)
        self.chamber_wall = 2 * math.sqrt(math.pi * shot.chamber_volume * shot.base_start)
        self.friction_factor = (13.2 + 4 * math.log10(100 * self.bore_diameter)) ** -2
        self.cv = powder.gas_constant / (powder.gamma - 1)

    def gas(self, travel: float, v: float, burnt: float, heat: float, friction: float):
        shot, powder = self.shot, self.shot.powder
        burnt = min(max(burnt, 0.0), 1.0)
        gas = shot.primer_gas + shot.charge * burnt
        kinetic = 0.5 * (shot.bullet.mass_kg + self.gradient.kinetic * self.moved) * v * v
        thermal = gas * powder.impetus / (powder.gamma - 1) - kinetic - heat - friction
        solid = shot.charge * (1 - burnt) / powder.solid_density
        free = shot.chamber_volume + shot.bore_area * travel - solid - gas * powder.covolume
        if free <= 0:
            raise ValueError("the charge doesn't fit in the case")
        return burnt, gas, thermal / (gas * self.cv), (powder.gamma - 1) * thermal / free

    def base(self, mean: float, travel: float, v: float) -> tuple[float, float, float]:
        """Base pressure, breech pressure and bullet acceleration."""
        shot = self.shot
        ahead = piston_pressure(v) if shot.air_resistance else 0.0
        opposing = shot.resistance(travel) + ahead
        ratio = self.moved / shot.bullet.mass_kg
        base = (mean + self.gradient.mean * ratio * opposing) / (1 + self.gradient.mean * ratio)
        net = base - opposing
        if v <= 0 and net <= 0:
            return mean, mean, 0.0
        return base, base + self.gradient.breech * ratio * net, net * shot.bore_area / shot.bullet.mass_kg

    def rhs(self, _t: float, y: np.ndarray) -> list[float]:
        shot, powder = self.shot, self.shot.powder
        travel, v, burnt, heat, friction = y.tolist()
        travel, v = max(travel, 0.0), max(v, 0.0)
        burnt, gas, temperature, mean = self.gas(travel, v, burnt, heat, friction)
        _, _, acceleration = self.base(mean, travel, v)

        loss = shot.heat
        dheat = 0.0
        if loss.factor > 0:
            area = self.chamber_wall + math.pi * self.bore_diameter * travel
            density = gas / (shot.chamber_volume + shot.bore_area * travel)
            forced = self.friction_factor * powder.gamma * self.cv * density * v / 2
            wall = loss.wall_temperature + heat / (area * loss.shell_thickness * loss.shell_heat_capacity)
            dheat = loss.factor * (forced + loss.free_convection) * area * max(temperature - wall, 0.0)
        return [v, acceleration, powder.burn_rate(burnt, mean), dheat, shot.resistance(travel) * shot.bore_area * v]


def simulate(shot: Shot, stops: tuple[float, ...] = (), rtol: float = 1e-7, max_step: float = 1e-5) -> Result:
    """Integrate from ignition until the base reaches the muzzle.

    `stops` are base-to-muzzle distances that must appear as rows in the result.
    """
    system = _System(shot)
    events = []
    for distance in sorted({0.0, *stops}, reverse=True):
        if not 0 <= distance < shot.travel:
            raise ValueError(f"the base is never {distance} m from the muzzle: its travel is {shot.travel:.3f} m")

        def reached(_t, y, target=shot.travel - distance):
            return y[0] - target

        reached.terminal = distance == 0
        reached.direction = 1
        events.append(reached)

    solution = solve_ivp(
        system.rhs, (0.0, 0.05), [0.0] * 5, method="RK45", events=events, rtol=rtol,
        atol=[1e-9, 1e-5, 1e-9, 1e-6, 1e-6], max_step=max_step,
    )
    if solution.status != 1:
        raise ValueError("the bullet didn't leave the barrel within 50 ms")

    rows = {float(t): y for t, y in zip(solution.t, solution.y.T, strict=True)}
    for distance, times, states in zip(sorted({0.0, *stops}, reverse=True), solution.t_events, solution.y_events, strict=True):
        for near in [t for t in rows if abs(t - times[0]) < 1e-10]:
            del rows[near]
        state = states[0].copy()
        state[0] = shot.travel - distance
        rows[float(times[0])] = state
    t = np.array(sorted(rows))
    travel, v, burnt, heat, friction = np.array([rows[s] for s in t]).T
    gas = [system.gas(*row) for row in zip(travel, v, burnt, heat, friction, strict=True)]
    mean = np.array([g[3] for g in gas])
    bases = [system.base(p, x, u) for p, x, u in zip(mean, travel, v, strict=True)]
    return Result(
        shot=shot, gradient=system.gradient, t=t, travel=travel, v=v, mean_pressure=mean,
        base_pressure=np.array([b[0] for b in bases]),
        breech_pressure=np.array([b[1] for b in bases]),
        temperature=np.array([g[2] for g in gas]),
        burnt=np.array([g[0] for g in gas]),
        heat_lost=heat, friction_work=friction,
    )
