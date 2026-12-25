import json
import math

import manifold3d as m3
import numpy as np
import pytest
from PIL import Image, ImageDraw

from conftest import EXAMPLES
from ssim.cli import main
from ssim.geometry import mesh as meshes
from ssim.geometry.mesh import GeometryError
from ssim.geometry.prep import prepare
from ssim.geometry.section import read_section

# A 150 mm half section in (z, r): one outline of tube, thread end, two coned baffles and a cap.
OUTLINE = [(0, 18), (150, 18), (150, 5), (146, 5), (146, 15), (105, 15), (95, 5), (92, 5), (102, 15), (60, 15), (50, 5), (47, 5),
           (57, 15), (12, 15), (12, 5.8), (0, 5.8)]
VOLUME = 2 * math.pi * abs(sum((b[0] - a[0]) * (a[1] ** 2 + a[1] * b[1] + b[1] ** 2) / 6 for a, b in zip(OUTLINE, OUTLINE[1:] + OUTLINE[:1])))


def draw(path, loops, scale=10, margin=20, below=0, both=False, line=False, hatch=False):
    """The half section with the axis `below` pixels above the image's bottom edge. Drawn at 4x for soft edges."""
    k = 4
    length, radius = max(z for l in loops for z, _ in l), max(r for l in loops for _, r in l)
    wide = int(length * scale) + 2 * margin
    axis = int(radius * scale) + margin
    tall = axis * 2 if both else axis + below
    image = Image.new("L", (wide * k, tall * k), 255)
    pen = ImageDraw.Draw(image)
    for sign in (-1, 1) if both else (-1,):
        for loop in loops:
            pen.polygon([((margin + z * scale) * k, (axis + sign * r * scale) * k) for z, r in loop], fill=0)
    if line:
        for x in range(0, wide, 40):
            pen.rectangle([x * k, (axis - 1) * k, (x + 25) * k, (axis + 1) * k], fill=0)
    if hatch:
        for x in range(0, wide * k, 12 * k):
            pen.line([(x, 0), (x + tall * k, tall * k)], fill=255, width=5 * k)
    image = image.resize((wide, tall), Image.LANCZOS)
    image.save(path)
    return path


def check(section, bore=10.0):
    assert section.length_mm == pytest.approx(150, abs=0.1)
    assert section.od_mm == pytest.approx(36, abs=0.15)
    assert section.bore_mm == pytest.approx(bore, abs=0.15)
    assert section.solid().volume() == pytest.approx(VOLUME, rel=0.01)


@pytest.mark.parametrize("kind", ["png", "jpg", "svg"])
def test_formats(kind, tmp_path):
    path = tmp_path / f"half.{kind}"
    if kind == "svg":
        points = " ".join(f"{z},{18 - r}" for z, r in OUTLINE)
        path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 150 18"><polygon points="{points}" fill="#333"/></svg>')
    else:
        draw(path, [OUTLINE])
    check(read_section(path, length_mm=150))


def test_axis_choices(tmp_path):
    half = draw(tmp_path / "half.png", [OUTLINE], below=60)
    # The length and the diameter together place the axis, whatever the margin.
    check(read_section(half, 150, 36))
    check(read_section(half, 150, axis=200))
    with pytest.raises(GeometryError, match="scales"):
        read_section(half, 150, 36, axis="bottom")
    full = read_section(draw(tmp_path / "full.png", [OUTLINE], both=True, line=True), od_mm=36)
    check(full)
    assert any("full section" in n for n in full.notes) and any("along the axis" in n for n in full.notes)


@pytest.mark.parametrize("side, turn", [("left", 2), ("up", 1), ("down", 3)])
def test_exit_direction(side, turn, tmp_path):
    draw(tmp_path / "half.png", [OUTLINE], both=True)
    turned = np.rot90(np.asarray(Image.open(tmp_path / "half.png")), turn)
    Image.fromarray(turned.copy()).save(tmp_path / "turned.png")
    section = read_section(tmp_path / "turned.png", 150, exit_side=side)
    check(section)
    # The threaded end has a wider hole than the cap.
    points = np.concatenate(section.outlines)
    assert points[points[:, 0] < 5, 1].min() == pytest.approx(5.8, abs=0.1)


def test_bad_drawings(tmp_path):
    assert any("hatching" in n for n in read_section(draw(tmp_path / "hatch.png", [OUTLINE], hatch=True), 150).notes)
    closed = [(z, 0 if r == 5 else r) for z, r in OUTLINE]
    with pytest.raises(GeometryError, match="bore is closed"):
        read_section(draw(tmp_path / "closed.png", [closed]), 150)
    dark = draw(tmp_path / "dark.png", [OUTLINE])
    Image.fromarray(255 - np.asarray(Image.open(dark))).save(dark)
    with pytest.raises(GeometryError, match="--invert"):
        read_section(dark, 150)
    check(read_section(dark, 150, invert=True))
    Image.new("L", (400, 200), 255).save(tmp_path / "blank.png")
    with pytest.raises(GeometryError, match="one flat color"):
        read_section(tmp_path / "blank.png", 150)
    loose = read_section(draw(tmp_path / "loose.png", [OUTLINE, [(70, 9), (80, 9), (80, 12), (70, 12)]]), 150)
    assert any("2 separate pieces" in n for n in loose.notes)
    with pytest.raises(ValueError, match="scale"):
        read_section(dark)


def test_a_real_can_survives_the_round_trip(tmp_path):
    """Draw the traditional can's section, read it back, and prepare it like any can."""
    solid = meshes.read_solid(EXAMPLES / "traditional" / "can.stl")
    cut = solid.rotate([90, 0, 0]).slice(0)
    loops = [[(-y, x) for x, y in loop] for loop in cut.to_polygons()]
    loops = [l for l in loops if np.mean([r for _, r in l]) > 0]
    section = read_section(draw(tmp_path / "can.png", loops, scale=12), length_mm=178)
    assert section.solid().volume() == pytest.approx(solid.volume(), rel=0.015)
    section.write(tmp_path / "out")
    result = prepare(tmp_path / "out" / "section.stl", "9mm-luger", 406.4, barrel_thread="1/2x28", thread_length_mm=12.7)
    assert result.ok and result.geometry["muzzle_z_mm"] == pytest.approx(12.7, abs=0.15)
    assert len(result.geometry["chambers"]) == 7


def test_command_line(tmp_path, capsys):
    path, out = draw(tmp_path / "half.png", [OUTLINE]), tmp_path / "out"
    assert main(["geometry", "section", str(path), "--length", "150", "--out", str(out), "--json"]) == 0
    printed = json.loads(capsys.readouterr().out)
    written = json.loads((out / "section.json").read_text())
    assert printed == written and written["mesh_check"]["open_edges"] == 0
    loop = m3.CrossSection([np.array(l)[:, ::-1] for l in written["outlines_zr_mm"]])
    assert loop.area() == pytest.approx(section_area(), rel=0.01)
    with pytest.raises(GeometryError, match="ssim geometry section"):
        meshes.read_part(path)


def section_area():
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(OUTLINE, OUTLINE[1:] + OUTLINE[:1]))) / 2
