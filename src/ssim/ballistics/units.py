import math

GRAIN = 6.479891e-5
INCH = 0.0254
FOOT = 0.3048
PSI = 6894.757293168
MPA = 1.0e6
WATER_DENSITY = 998.2
GAS_CONSTANT = 8.314462618
P_AMBIENT = 101325.0


def circle_area(diameter: float) -> float:
    return math.pi * diameter**2 / 4
