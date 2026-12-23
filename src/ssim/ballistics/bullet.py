"""Bullet outline as a body of revolution, `[[s, r], ...]` from the base forward."""

import math
from dataclasses import dataclass

NOSES = ("round", "ogive", "flat", "hollow_point")
BASES = ("flat", "boat_tail")


@dataclass(frozen=True)
class Bullet:
    id: str
    mass_kg: float
    diameter_m: float
    length_m: float
    nose: str
    nose_length_m: float
    meplat_diameter_m: float
    base: str = "flat"
    tail_length_m: float = 0.0
    tail_diameter_m: float = 0.0
    length_estimated: bool = False

    def __post_init__(self) -> None:
        if self.nose not in NOSES:
            raise ValueError(f"bullet {self.id}: nose must be one of {NOSES}")
        if self.base not in BASES:
            raise ValueError(f"bullet {self.id}: base must be one of {BASES}")
        if self.nose_length_m + self.tail_length_m > self.length_m:
            raise ValueError(f"bullet {self.id}: nose and tail are longer than the bullet")
        if not 0 <= self.meplat_diameter_m < self.diameter_m:
            raise ValueError(f"bullet {self.id}: meplat must be smaller than the bullet")

    def outline(self, nose_points: int = 40) -> list[list[float]]:
        radius = self.diameter_m / 2
        points = [[0.0, 0.0]]
        if self.base == "boat_tail":
            points += [[0.0, self.tail_diameter_m / 2], [self.tail_length_m, radius]]
        else:
            points.append([0.0, radius])
        shoulder = self.length_m - self.nose_length_m
        if shoulder > points[-1][0]:
            points.append([shoulder, radius])
        for i in range(1, nose_points + 1):
            f = i / nose_points
            points.append([shoulder + f * self.nose_length_m, self._nose_radius(f)])
        points[-1][0] = self.length_m
        if points[-1][1] > 0:
            points.append([self.length_m, 0.0])
        return points

    def _nose_radius(self, f: float) -> float:
        radius, tip = self.diameter_m / 2, self.meplat_diameter_m / 2
        drop = radius - tip
        if self.nose == "round":
            return tip + drop * math.sqrt(max(0.0, 1 - f * f))
        if self.nose == "flat":
            return radius - drop * f
        arc = (self.nose_length_m**2 + drop**2) / (2 * drop)
        return radius - arc + math.sqrt(arc**2 - (f * self.nose_length_m) ** 2)
