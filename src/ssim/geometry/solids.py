"""Watertight solids for mounts and barrels, built from their dimensions."""

import math

import manifold3d as m3
import numpy as np

from ssim.geometry.library import Mount

SEGMENTS = 128
# Mating threads are modelled as a male cylinder at the major diameter in a hole at the minor one, so they overlap and seal.
SEAL_OVERLAP = 0.05


def revolve(points: list[tuple[float, float]]) -> m3.Manifold:
    """Solid of revolution around z from an outline of (radius, z) points."""
    section = m3.CrossSection([np.array(points, dtype=float)], m3.FillRule.NonZero) if hasattr(m3, "FillRule") \
        else m3.CrossSection([np.array(points, dtype=float)])
    return m3.Manifold.revolve(section, SEGMENTS)


def tube(z0: float, z1: float, r_out: float, r_in: float = 0.0, r_in_end: float | None = None) -> m3.Manifold:
    end = r_in if r_in_end is None else r_in_end
    return revolve([(r_in, z0), (r_out, z0), (r_out, z1), (end, z1)])


def cone(z0: float, z1: float, r0: float, r1: float) -> m3.Manifold:
    return revolve([(0, z0), (r0, z0), (r1, z1), (0, z1)])


def mount_solid(m: Mount) -> m3.Manifold:
    """The mount in its own frame: the barrel shoulder rests at z = 0."""
    if m.stl is not None:
        from ssim.geometry.mesh import read_solid
        return read_solid(m.stl, m.stl_units)
    cut = 1.0
    seat, thread_end = m.seat_offset_mm, m.seat_offset_mm + m.can_thread_length_mm
    body = tube(seat - 0.01, thread_end, m.can_thread.major_mm / 2)
    if seat + m.rear_overhang_mm > 0:
        body += tube(-m.rear_overhang_mm, seat, m.flange_od_mm / 2)
    end = thread_end + m.nose_length_mm
    if m.nose_length_mm:
        body += tube(thread_end - 0.01, end, m.nose_od_mm / 2)
    back = min(-m.rear_overhang_mm, seat)
    body -= tube(back - cut, end + cut, m.bore_mm / 2)
    if m.rear_overhang_mm:
        body -= tube(back - cut, 0, m.rear_bore_mm / 2)
    for step in m.internal_steps:
        body -= cone(step["from_mm"], step["to_mm"], step["diameter_mm"] / 2,
                     step.get("end_diameter_mm", step["diameter_mm"]) / 2)
    hole = tube(-cut, m.barrel_thread_depth_mm, m.barrel_thread.internal_minor_mm / 2)
    if not m.device:
        return body - hole
    d = m.device
    device = tube(0, d["length_mm"], d["od_mm"] / 2) - tube(-cut, d["length_mm"] + cut, d["bore_mm"] / 2) - hole
    if d["slot_count"] and d["slot_width_mm"] and d["slot_length_mm"]:
        for i in range(int(d["slot_count"])):
            slot = m3.Manifold.cube([d["od_mm"], d["slot_width_mm"], d["slot_length_mm"] + cut])
            slot = slot.translate([0, -d["slot_width_mm"] / 2, d["length_mm"] - d["slot_length_mm"]])
            device -= slot.rotate([0, 0, 360 * i / d["slot_count"]])
    return body + device


def barrel_solid(shoulder_z: float, muzzle_z: float, length: float, bore: float, thread_major: float,
                 body_od: float, chamber: tuple[float, float], plug: float = 6.0) -> m3.Manifold:
    """Closed breech, open muzzle: body up to the shoulder, then the threaded end. `chamber` is its length and bore."""
    breech = muzzle_z - length
    r, thread = bore / 2, thread_major / 2
    body = max(body_od / 2, thread)
    outline = [(0, breech - plug), (body, breech - plug), (body, shoulder_z), (thread, shoulder_z),
               (thread, muzzle_z), (r, muzzle_z), (r, breech + chamber[0]), (chamber[1] / 2, breech + chamber[0]),
               (chamber[1] / 2, breech), (0, breech)]
    if math.isclose(body, thread):
        outline = [p for p in outline if p[1] != shoulder_z]
    return revolve(outline)
