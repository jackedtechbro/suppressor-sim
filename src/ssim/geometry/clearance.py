"""How close a tilted bullet comes to an off-centre can."""

import math
from dataclasses import dataclass

import numpy as np

from ssim.ballistics.bullet import Bullet
from ssim.geometry.library import Mount, Thread

SAAMI = "https://saami.org/wp-content/uploads/2025/07/SAAMI-Z299.6-202X-Suppressors-Approved-2025-07-30.pdf"
# SAAMI Z299.6 muzzle thread sheets: thread axis within a .007 in circle around the bore, shoulder and muzzle square to .0010 in.
THREAD_OFFSET_MM = 0.0035 * 25.4
SQUARENESS_MM = 0.0010 * 25.4
# Applied Ballistics gives under 1 degree as typical at the muzzle; a published M193 example stays under 2.
DEFAULT_YAW_DEG = 1.5
# Covers what the two allowances leave out: a bore cut .005 in small (0.06 mm per side), and fouling or half a degree more yaw.
TIGHT_BELOW_MM = 0.15


@dataclass(frozen=True)
class Joint:
    """One screwed or locked connection. It shifts what is ahead of it and tips it about its seat."""
    where: str
    kind: str
    z_mm: float
    offset_mm: float
    tilt_rad: float
    estimate: bool
    note: str

    def runout(self, z: float) -> float:
        return self.offset_mm + self.tilt_rad * max(0.0, z - self.z_mm)

    def report(self) -> dict:
        return {"where": self.where, "kind": self.kind, "z_mm": round(self.z_mm, 3), "offset_mm": round(self.offset_mm, 4),
                "tilt_deg": round(math.degrees(self.tilt_rad), 4), "estimate": self.estimate, "note": self.note}


@dataclass(frozen=True)
class Runout:
    """Off-centre distance along the can. `scale` fits the default shape to a value measured at the front."""
    joints: tuple[Joint, ...]
    scale: float = 1.0

    def at(self, z: float, joints: int | None = None) -> float:
        """Joints vary independently, so they add as a root sum of squares."""
        return self.scale * math.sqrt(sum(j.runout(z) ** 2 for j in self.joints[:joints]))

    def measured(self, front_z: float, value: float | None) -> "Runout":
        if value is None:
            return self
        if not 0 <= value <= 10:
            raise ValueError("the runout must be 0 to 10 mm, measured per side at the front of the suppressor")
        return Runout(self.joints, value / Runout(self.joints).at(front_z))


def barrel_joint(thread: Thread, seat_z: float, contact_od_mm: float, on_muzzle: bool = False) -> Joint:
    """The barrel's own thread. A wider shoulder holds the can straighter for the same squareness."""
    if on_muzzle:
        contact = thread.external_minor_mm
    else:
        contact = max(contact_od_mm, thread.major_mm + 1)
    published = thread.source == SAAMI
    note = (f"SAAMI Z299.6 limits: thread within .0035 in of the bore, {'muzzle' if on_muzzle else 'shoulder'} square within "
            f".0010 in over {contact:.1f} mm") + ("" if published else f"; SAAMI doesn't cover {thread.id}, so its other threads' limits are assumed")
    return Joint("barrel", "direct_thread", seat_z, THREAD_OFFSET_MM, SQUARENESS_MM / contact, not published, note)


def mount_joints(mount: Mount, seat_z: float) -> list[Joint]:
    """Joints a mount adds ahead of the barrel: its lock, if it has one, then its thread into the next part."""
    joints = []
    if mount.kind == "hub_qd":
        od = mount.device["od_mm"] if mount.device else mount.can_thread.major_mm
        joints.append(Joint(mount.id, "qd_lock", seat_z, THREAD_OFFSET_MM, SQUARENESS_MM / od, True,
                            f"No maker publishes a lock's repeatability; taken as good as a SAAMI thread seated on the {od:.1f} mm device"))
    hub = mount.can_thread.major_mm > 30
    contact = max(mount.flange_od_mm, mount.can_thread.major_mm)
    joints.append(Joint(mount.id, "hub_thread" if hub else "adapter_thread", seat_z + mount.seat_offset_mm, THREAD_OFFSET_MM,
                        SQUARENESS_MM / contact, True,
                        f"No published tolerance; SAAMI's muzzle thread limits assumed, over the {contact:.1f} mm flange"))
    return joints


def center_of_mass_m(outline: list[list[float]]) -> float:
    """From the base, for a bullet of even density."""
    s, r = np.array(outline).T
    a, b, h = r[:-1], r[1:], np.diff(s)
    volume = h * (a * a + a * b + b * b) / 3
    moment = volume * s[:-1] + h * h * (a * a + 2 * a * b + 3 * b * b) / 12
    return float(moment.sum() / volume.sum())


def swept_radius_mm(bullet: Bullet, yaw_deg: float) -> float:
    """Radius of the hole a bullet needs when it flies with this much yaw, turning about its center of mass."""
    if not 0 <= yaw_deg <= 10:
        raise ValueError("the yaw must be 0 to 10 degrees")
    outline = bullet.outline()
    s, r = np.array(outline).T
    yaw = math.radians(yaw_deg)
    return 1000 * float((np.abs(s - center_of_mass_m(outline)) * math.sin(yaw) + r * math.cos(yaw)).max())


def verdict(gap_mm: float) -> str:
    return "fail" if gap_mm <= 0 else "tight" if gap_mm < TIGHT_BELOW_MM - 5e-4 else "pass"


def add_worst_case(spots: list[dict], bullets: list[Bullet], runout: Runout, yaw_deg: float | None, runout_mm: float | None,
                   front_z: float, joints_before: dict[str, int] | None = None) -> dict | None:
    """Put the worst case on each spot, and return the summary. `joints_before` limits a mount's own bore to the joints behind it."""
    if not spots:
        return None
    runout = runout.measured(front_z, runout_mm)
    yaw = DEFAULT_YAW_DEG if yaw_deg is None else yaw_deg
    swept, bullet = max(((swept_radius_mm(b, yaw), b) for b in bullets), key=lambda x: x[0])
    for spot in spots:
        off = runout.at(spot["z_mm"], (joints_before or {}).get(spot["where"]))
        gap = spot["diameter_mm"] / 2 - swept - off
        spot["runout_mm"] = round(off, 3)
        spot["worst_gap_per_side_mm"] = round(gap, 3)
        spot["verdict"] = verdict(gap)
    worst = min(spots, key=lambda s: s["worst_gap_per_side_mm"])
    return {
        "verdict": worst["verdict"], "worst_gap_per_side_mm": worst["worst_gap_per_side_mm"], "worst_at": worst["where"],
        "worst_z_mm": worst["z_mm"], "centered_gap_per_side_mm": min(s["clearance_per_side_mm"] for s in spots),
        "tight_below_mm": TIGHT_BELOW_MM,
        "bullet": bullet.id, "bullet_length_mm": round(1000 * bullet.length_m, 3), "yaw_deg": yaw,
        "yaw_source": "default" if yaw_deg is None else "user", "swept_radius_mm": round(swept, 3),
        "runout_at_front_mm": round(runout.at(front_z), 3), "runout_source": "default" if runout_mm is None else "user",
        "joints": [j.report() for j in runout.joints],
    }
