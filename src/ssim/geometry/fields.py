"""The numbers that describe a mount, and their limits. The run service checks uploads with them, so nothing here may need a package."""

import math

REGISTERS = ("shoulder", "muzzle")
# name: (title, minimum, maximum, default, required, help). Drives the check, the form schema and the docs.
FIELDS = {
    "barrel_thread_depth_mm": ("Barrel thread depth", 3, 60, None, True, "Depth of the female thread from the barrel seat, in the mount or its muzzle device"),
    "seat_offset_mm": ("Barrel seat to can seat", -40, 80, None, True,
                       "From the face the barrel shoulder rests on, forward to the face that rests on the can"),
    "can_thread_length_mm": ("Can thread length", 3, 60, None, True, "Male thread that goes into the can"),
    "flange_od_mm": ("Flange OD", 8, 60, None, True, "Diameter of the body behind the can"),
    "bore_mm": ("Bore", 5, 30, None, True, "Smallest through hole in the mount body, or the hole the muzzle device passes"),
    "rear_overhang_mm": ("Rear overhang", 0, 80, 0.0, False, "Body that reaches back past the barrel seat"),
    "rear_bore_mm": ("Rear overhang bore", 8, 50, 20.0, False, "Hole in the rear overhang that the barrel passes"),
    "nose_length_mm": ("Nose length", 0, 80, 0.0, False, "Body past the end of the can thread"),
    "nose_od_mm": ("Nose OD", 8, 60, None, False, "Default: just under the can thread's root"),
}


def check_fields(where: str, values: dict, table: dict) -> dict:
    if unknown := set(values) - set(table):
        raise ValueError(f"{where}: unknown field {', '.join(sorted(unknown))}")
    out = {}
    for name, (_, low, high, default, required, _) in table.items():
        value = values.get(name, default)
        if value is None:
            if required:
                raise ValueError(f"{where}: {name} is missing")
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{where}: {name} is {value!r}; it must be a number from {low} to {high}")
        out[name] = value
    return out
