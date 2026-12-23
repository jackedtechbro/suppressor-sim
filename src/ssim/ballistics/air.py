"""The air column between the bullet nose and the muzzle.

A 1-D Lagrangian solution with the nose as a prescribed piston, so the precursor
shock forms where the real velocity history puts it.
"""

from dataclasses import dataclass

import numpy as np

from ssim.ballistics.model import AIR_GAMMA, AIR_R, AIR_T, Result
from ssim.ballistics.units import P_AMBIENT

CELLS = 400
ARRIVAL_OVERPRESSURE = 0.01
QUADRATIC_VISCOSITY = 2.0
LINEAR_VISCOSITY = 0.3
COURANT = 0.4

AIR_DENSITY = P_AMBIENT / (AIR_R * AIR_T)


@dataclass(frozen=True)
class AirColumn:
    """State from the nose to the muzzle; `arrived` is when the shock got there."""

    x: np.ndarray
    rho: np.ndarray
    u: np.ndarray
    p: np.ndarray
    arrived: float | None

    @property
    def temperature(self) -> np.ndarray:
        return self.p / (self.rho * AIR_R)


def air_ahead(result: Result, until: float, cells: int = CELLS) -> AirColumn:
    """Push the air with the bullet nose from ignition to `until`.

    Stops early, with `arrived` set, once the shock reaches the muzzle.
    """
    nose = result.x_base + result.shot.bullet.length_m
    x = np.linspace(nose[0], 0.0, cells + 1)
    mass = AIR_DENSITY * np.diff(x)
    u = np.zeros(cells + 1)
    p = np.full(cells, P_AMBIENT)
    energy = p / ((AIR_GAMMA - 1) * AIR_DENSITY)
    t = float(result.t[np.argmax(result.travel > 0) - 1])
    arrived = None
    while t < until:
        width = np.diff(x)
        rho = mass / width
        closing = np.minimum(np.diff(u), 0.0)
        sound = np.sqrt(AIR_GAMMA * p / rho)
        viscous = rho * (QUADRATIC_VISCOSITY * closing**2 - LINEAR_VISCOSITY * sound * closing)
        dt = min(until - t, COURANT * float(np.min(width / (sound + 4 * np.abs(closing) + 1e-9))))
        stress = p + viscous
        node_mass = (mass[:-1] + mass[1:]) / 2
        u[1:-1] -= dt * np.diff(stress) / node_mass
        u[-1] -= dt * (P_AMBIENT - stress[-1]) / (mass[-1] / 2)
        t += dt
        new_nose = float(np.interp(t, result.t, nose))
        u[0] = (new_nose - x[0]) / dt
        x = x + dt * u
        volume_change = np.diff(x) / mass - 1 / rho
        # The pressure work uses the average of the old and new pressure.
        new_volume = np.diff(x) / mass
        half = (AIR_GAMMA - 1) / 2 * volume_change / new_volume
        p_new = ((AIR_GAMMA - 1) * (energy - viscous * volume_change) / new_volume - half * p) / (1 + half)
        energy = energy - ((p + p_new) / 2 + viscous) * volume_change
        p = p_new
        if p[-1] > (1 + ARRIVAL_OVERPRESSURE) * P_AMBIENT:
            arrived = t
            break

    centres = (x[:-1] + x[1:]) / 2
    rho = mass / np.diff(x)
    stations = np.concatenate([[x[0]], centres[1:-1], [0.0]])
    return AirColumn(
        x=stations,
        rho=np.interp(stations, centres, rho),
        u=np.interp(stations, x, u),
        p=np.interp(stations, centres, p),
        arrived=arrived,
    )
