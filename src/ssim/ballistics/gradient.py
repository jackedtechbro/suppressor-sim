"""Pressure, density and velocity distribution of the gas behind the bullet.

`xi` is the fraction of the volume behind the bullet that lies between the breech
and a station, so a chamber wider than the bore is handled by volume, not length.
"""

from dataclasses import dataclass

import numpy as np
from scipy.integrate import quad
from scipy.optimize import brentq

MODELS = ("lagrange", "pidduck_kent")


@dataclass(frozen=True)
class Gradient:
    """Shape factors for one charge-to-bullet mass ratio.

    With `drop = (gas mass moved) * acceleration / bore area`, the pressure rise
    over the base pressure is `breech * drop` at the breech and `mean * drop` on
    average. `kinetic` is the gas kinetic energy as a fraction of `w v^2 / 2`.
    """

    model: str
    breech: float
    mean: float
    kinetic: float
    omega: float = 0.0
    gamma: float = 1.25

    def pressure(self, xi: np.ndarray, base: float, breech: float) -> np.ndarray:
        if self.model == "lagrange":
            shape = 1 - xi**2
        else:
            k = self.gamma / (self.gamma - 1)
            tail = (1 - self.omega) ** k
            shape = ((1 - self.omega * xi**2) ** k - tail) / (1 - tail)
        return base + (breech - base) * shape

    def density_shape(self, xi: np.ndarray) -> np.ndarray:
        if self.model == "lagrange":
            return np.ones_like(xi)
        return (1 - self.omega * xi**2) ** (1 / (self.gamma - 1))


def make_gradient(model: str, mass_ratio: float, gamma: float) -> Gradient:
    if model == "lagrange":
        return Gradient(model, 1 / 2, 1 / 3, 1 / 3, gamma=gamma)
    if model != "pidduck_kent":
        raise ValueError(f"unknown gradient model {model!r}, expected one of {MODELS}")

    k = gamma / (gamma - 1)

    def integral(power: float, omega: float, weight: int = 0) -> float:
        return quad(lambda s: s**weight * (1 - omega * s * s) ** power, 0, 1)[0]

    def residual(omega: float) -> float:
        return 2 * k * omega * integral(k - 1, omega) - mass_ratio * (1 - omega) ** k

    omega = brentq(residual, 0.0, 1 - 1e-9, xtol=1e-14)
    base = (1 - omega) ** k
    return Gradient(
        model,
        breech=(1 / base - 1) / mass_ratio,
        mean=(integral(k, omega) / base - 1) / mass_ratio,
        kinetic=integral(k - 1, omega, 2) / integral(k - 1, omega),
        omega=omega,
        gamma=gamma,
    )
