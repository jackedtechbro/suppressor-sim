import copy

import numpy as np
import pytest

from ssim.geometry import mesh as meshes
from ssim.geometry.library import (
    GENERIC_ADAPTERS, build_mount, find_thread, form_schema, generic_mount, load_mount, load_threads, read_entries,
)
from ssim.geometry.solids import mount_solid

THREADS = load_threads()
ENTRIES = read_entries()
CUSTOM = {
    "id": "mine", "name": "Mine", "kind": "hub_direct", "barrel_threads": ["1/2x28"], "can_thread": "1-3/8x24",
    "dimensions": {"barrel_thread_depth_mm": 16, "seat_offset_mm": 5, "can_thread_length_mm": 11, "flange_od_mm": 38, "bore_mm": 11},
}


def check_solid(mount):
    solid = meshes.from_solid(mount_solid(mount))
    check = meshes.mesh_check(solid)
    assert check["open_edges"] == 0 and check["signed_volume_mm3"] > 0
    assert solid.vertices[:, 2].max() == pytest.approx(mount.front_mm, abs=1e-6)
    bore = min(mount.bore_mm, mount.device["bore_mm"]) if mount.device else mount.bore_mm
    assert 2 * meshes.bore_profile(solid, 0.2).r.min() == pytest.approx(min(bore, mount.barrel_thread.internal_minor_mm), abs=0.02)


@pytest.mark.parametrize("wanted", [
    "1/2x28", "5/8x24", "M13.5x1 LH", "1/2x36", "3/8x24", "M14x1 LH", "3/4x16", "5/8x32", "M15x1", "M18x1", "1-3/8x24"])
def test_seed_threads(wanted):
    assert find_thread(wanted, THREADS)


@pytest.mark.parametrize("text, thread", [
    ("½×28", "1/2x28"), ("1/2-28", "1/2x28"), (".5x28", "1/2x28"), ("13.5x1 LH", "M13.5x1LH"), ("1.375x24", "1-3/8x24"),
    ("1 3/8-24", "1-3/8x24"), ("1⅜×24", "1-3/8x24"), ("hub", "1-3/8x24"),
    ("1.5x8", "1-1/2x8"), ("1½×8", "1-1/2x8"), ("1 1/2-8", "1-1/2x8"), ("1-1/2x8", "1-1/2x8")])
def test_thread_names(text, thread):
    assert find_thread(text, THREADS).id == thread


def test_thread_dimensions():
    half = THREADS["1/2x28"]
    assert half.internal_minor_mm / 25.4 == pytest.approx(0.4613, abs=1e-3)  # ASME B1.1 basic minor diameter
    assert half.length_for("rimfire") == (10.67, False) and half.length_for("rifle") == (15.75, False)
    assert not THREADS["9/16x24"].mates(THREADS["9/16x24LH"])


@pytest.mark.parametrize("mount_id", ENTRIES)
def test_library_mounts(mount_id):
    doc = ENTRIES[mount_id]
    for thread in doc["barrel_threads"]:
        check_solid(build_mount(doc, THREADS, thread))
    for name, origin in doc["provenance"].items():
        assert origin.get("estimate") and origin["note"] or doc["sources"][origin["source"]]["url"].startswith("https://"), name


def test_generic_mounts():
    pairs = list(GENERIC_ADAPTERS) + [(t.id, "1-3/8x24") for t in THREADS.values() if t.major_mm < 20]
    pairs.append(("1/2x28", "1-1/2x8"))
    for barrel, can in pairs:
        mount = generic_mount(THREADS[barrel], THREADS[can])
        check_solid(mount)
        assert mount.flange_od_mm > mount.can_thread.major_mm
        assert set(mount.estimated) == set(mount.provenance)


@pytest.mark.parametrize("change, message", [
    (lambda d: d["dimensions"].pop("bore_mm"), "bore_mm is missing"),
    (lambda d: d.update(can_thread="5/8x24", dimensions=d["dimensions"] | {"bore_mm": 14}), "leaves no wall"),
    (lambda d: d["dimensions"].update(bore_mm="wide"), "must be a number"),
    (lambda d: d["dimensions"].update(depth=1), "unknown field"),
    (lambda d: d["dimensions"].update(barrel_thread_depth_mm=30), "deeper than the mount"),
    (lambda d: d.update(barrel_threads=["7/9x3"]), "unknown thread"),
    (lambda d: d.update(kind="booster"), "kind must be")])
def test_bad_custom_mounts(change, message):
    doc = copy.deepcopy(CUSTOM)
    change(doc)
    with pytest.raises(ValueError, match=message):
        load_mount(doc)


def test_library_needs_provenance():
    doc = copy.deepcopy(ENTRIES["ecco-hub-direct"])
    del doc["provenance"]["flange_od_mm"]
    with pytest.raises(ValueError, match="flange_od_mm has no provenance"):
        build_mount(doc, THREADS, "1/2x28")


def test_custom_thread_and_steps():
    doc = CUSTOM | {"barrel_threads": [{"major_mm": 13, "pitch_mm": 1, "hand": "left"}],
                    "internal_steps": [{"from_mm": 13, "to_mm": 17, "diameter_mm": 14, "end_diameter_mm": 20}]}
    mount = load_mount(doc)
    assert mount.barrel_thread.left_hand
    profile = meshes.bore_profile(meshes.from_solid(mount_solid(mount)))
    assert profile.at(15.5) == pytest.approx(8.9, abs=0.1)


def test_measured_mount_replaces_estimates():
    mount = load_mount({"base": "dead-air-keymo-hub", "device": {"bore_mm": 10.5}, "dimensions": {"flange_od_mm": 39}}, "5/8x24")
    assert mount.device["bore_mm"] == 10.5 and mount.flange_od_mm == 39
    assert "device.bore_mm" not in mount.estimated and "seat_offset_mm" in mount.estimated


def test_mount_from_stl(tmp_path):
    plain = load_mount(CUSTOM)
    made = meshes.from_solid(mount_solid(plain))
    made.vertices = made.vertices / 25.4
    meshes.write_stl(made, tmp_path / "mount.stl")
    loaded = load_mount(CUSTOM | {"stl": str(tmp_path / "mount.stl"), "stl_units": "in"})
    assert mount_solid(loaded).volume() == pytest.approx(mount_solid(plain).volume(), rel=1e-3)


def test_form_schema_covers_the_checked_fields():
    schema = form_schema()["properties"]
    assert set(CUSTOM["dimensions"]) == set(schema["dimensions"]["required"])
    assert "1/2x28" in schema["can_thread"]["oneOf"][0]["enum"]
    assert np.isfinite(schema["device"]["properties"]["bore_mm"]["maximum"])
