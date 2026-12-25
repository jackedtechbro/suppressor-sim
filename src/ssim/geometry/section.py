"""Turn a half-section drawing (PNG, JPG or SVG) into a profile in mm and a revolved STL."""

import io
import json
from dataclasses import dataclass, field
from pathlib import Path

import manifold3d as m3
import numpy as np
from scipy import ndimage

from ssim.geometry import mesh as meshes
from ssim.geometry.mesh import GeometryError
from ssim.geometry.solids import SEGMENTS

IMAGES = (".png", ".jpg", ".jpeg", ".svg")
EXITS = ("right", "left", "up", "down")
AXES = ("auto", "bottom", "top", "center")
# An SVG has no pixels of its own, so it is drawn this wide.
SVG_WIDTH = 3000
MAX_SIDE = 6000
MIN_SIDE = 100
SMOOTH_PX = 0.35
COARSE_MM = 0.2


@dataclass
class Section:
    """`outlines` are closed loops of (z, r) in mm: z = 0 at the rear, +z toward the exit. Holes run the other way around."""
    outlines: list[np.ndarray]
    length_mm: float
    od_mm: float
    bore_mm: float
    mm_per_pixel: float
    axis_px: float
    source: str
    notes: list[str] = field(default_factory=list)

    def solid(self) -> m3.Manifold:
        loops = [loop[:, ::-1].copy() for loop in self.outlines]
        return m3.Manifold.revolve(m3.CrossSection(loops), SEGMENTS)

    def report(self) -> dict:
        return {
            "source": self.source, "units": "mm", "length_mm": round(self.length_mm, 3), "od_mm": round(self.od_mm, 3),
            "bore_mm": round(self.bore_mm, 3), "mm_per_pixel": round(self.mm_per_pixel, 5), "axis_px": round(self.axis_px, 2),
            "outlines_zr_mm": [np.round(loop, 4).tolist() for loop in self.outlines], "warnings": self.notes,
        }

    def write(self, folder: Path) -> dict:
        """section.stl for `prep`, and section.json for the 2D mode. Returns the mesh check."""
        folder.mkdir(parents=True, exist_ok=True)
        check = meshes.mesh_check(meshes.write_stl(meshes.from_solid(self.solid()), folder / "section.stl"))
        (folder / "section.json").write_text(json.dumps(self.report() | {"mesh_check": check}, indent=2, allow_nan=False) + "\n")
        return check


def _load(path: Path) -> np.ndarray:
    """Brightness from 0 to 1, on a white page."""
    from PIL import Image, ImageOps
    suffix = path.suffix.lower()
    if suffix not in IMAGES:
        raise GeometryError(f"{path.name}: only PNG, JPG and SVG drawings are supported")
    data = path.read_bytes()
    try:
        if suffix == ".svg":
            import resvg_py
            data = bytes(resvg_py.svg_to_bytes(svg_string=data.decode("utf-8"), width=SVG_WIDTH))
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA")
    except Exception as error:
        raise GeometryError(f"{path.name}: can't read it as an image ({error})") from error
    if min(image.size) < 2 or max(image.size) < MIN_SIDE:
        raise GeometryError(f"{path.name}: {image.size[0]} x {image.size[1]} pixels is too small")
    if max(image.size) > MAX_SIDE:
        image.thumbnail((MAX_SIDE, MAX_SIDE))
    page = Image.new("RGBA", image.size, "white")
    return np.asarray(Image.alpha_composite(page, image).convert("L"), dtype=float) / 255


def _split(gray: np.ndarray) -> tuple[float, float]:
    """Average dark and light level, split where the two groups differ most (Otsu)."""
    count, edges = np.histogram(gray, 256, (0, 1))
    middle = (edges[1:] + edges[:-1]) / 2
    below, total = np.cumsum(count), np.cumsum(count * middle)
    above = below[-1] - below
    with np.errstate(divide="ignore", invalid="ignore"):
        spread = below * above * (total / below - (total[-1] - total) / above) ** 2
    k = int(np.nanargmax(np.where(np.isfinite(spread), spread, -1)))
    if not below[k] or not above[k]:
        raise GeometryError("the drawing is one flat color")
    return float(total[k] / below[k]), float((total[-1] - total[k]) / above[k])


def _agree(a: np.ndarray, b: np.ndarray) -> float:
    return float((a & b).sum() / max(1, (a | b).sum()))


def _halves(metal: np.ndarray, axis: float) -> tuple[np.ndarray, np.ndarray]:
    """The metal above the axis and the mirrored metal below it, both counted away from the axis."""
    middle = int(round(axis))
    n = min(middle, metal.shape[0] - middle)
    return metal[middle - n:middle][::-1], metal[middle:middle + n]


def read_section(path: Path, length_mm: float | None = None, od_mm: float | None = None, axis: str | float = "auto",
                 exit_side: str = "right", invert: bool = False) -> Section:
    """`length_mm` and `od_mm` are the metal's overall size; one sets the scale, and both together also find the axis.

    `axis` is where the bore's center line runs once the exit is turned to the right: an edge of the image, its center (a full
    section), or a pixel row.
    """
    from contourpy import contour_generator
    path = Path(path)
    for name, value in (("length", length_mm), ("diameter", od_mm)):
        if value is not None and not 1 <= value <= 2000:
            raise ValueError(f"the {name} must be 1 to 2000 mm")
    if length_mm is None and od_mm is None:
        raise ValueError("give the can's length or outside diameter, to set the scale")
    if exit_side not in EXITS:
        raise ValueError(f"the exit must be {', '.join(EXITS)}")
    if axis not in AXES:
        try:
            axis = float(axis)
        except ValueError:
            raise ValueError(f"the axis must be {', '.join(AXES)} or a pixel row") from None

    gray, notes = _load(path), []
    # The exit goes to the right.
    gray = {"right": gray, "left": gray[:, ::-1], "up": np.rot90(gray, -1), "down": np.rot90(gray, 1)}[exit_side]
    if invert:
        gray = 1 - gray
    dark, light = _split(gray)
    if light - dark < 0.2:
        raise GeometryError("the metal and the background are too close in brightness")
    # 1 is metal, 0 is background, and the edge runs halfway.
    ink = np.clip((light - gray) / (light - dark), 0, 1)
    metal = ink > 0.5
    height = metal.shape[0]
    # A tightly cropped drawing has metal at its edges too, but never at all of them.
    if np.concatenate([metal[0], metal[-1], metal[:, 0], metal[:, -1]]).mean() > 0.98:
        raise GeometryError("the background is dark. The metal must be darker than the background, so use --invert")
    away = ndimage.distance_transform_edt(metal) + ndimage.distance_transform_edt(~metal)
    middling = (np.abs(ink - 0.5) < 0.35) & (away > 3)
    if middling.sum() > 0.01 * metal.sum():
        notes.append("parts of the drawing are neither dark nor light. Fill the metal with one solid color")

    labels, count = ndimage.label(metal, np.ones((3, 3)))
    area = np.bincount(labels.ravel(), minlength=count + 1)
    boxes = ndimage.find_objects(labels)
    specks = {i for i in range(1, count + 1) if area[i] < max(9, 2e-4 * metal.sum())}
    tall = max((boxes[i - 1][0].stop - boxes[i - 1][0].start for i in range(1, count + 1)), default=0)
    parts = [i for i in range(1, count + 1) if i not in specks]

    def bounds(ids) -> tuple[int, int, int, int]:
        used = [boxes[i - 1] for i in ids]
        return (min(b[0].start for b in used), max(b[0].stop for b in used), min(b[1].start for b in used), max(b[1].stop for b in used))

    # A drawn center line is thin, and lies on the axis or below all the metal of a half section.
    thin = {i for i in parts if boxes[i - 1][0].stop - boxes[i - 1][0].start <= max(6, 0.015 * tall)}
    solid_parts = [i for i in parts if i not in thin]
    if not solid_parts:
        raise GeometryError("found no filled metal. Fill the cut faces with a solid dark color instead of outlining them")
    top, bottom, left, right = bounds(solid_parts)
    body = np.isin(labels, solid_parts)

    if axis == "auto":
        above, under = _halves(body, (top + bottom) / 2)
        if _agree(above, under) > 0.85:
            axis = "center"
            notes.append("read as a full section, because the two halves match")
        elif length_mm and od_mm:
            axis = top + od_mm / 2 * (right - left) / length_mm
        else:
            axis = "bottom"
    if axis == "center":
        axis = (top + bottom) / 2
    elif axis == "bottom":
        axis = float(height)
    elif axis == "top":
        gray, ink, metal, body, labels = (a[::-1] for a in (gray, ink, metal, body, labels))
        top, bottom, axis = height - bottom, height - top, float(height)
        boxes = [(slice(height - b[0].stop, height - b[0].start), b[1]) for b in boxes]
    if not top < axis:
        raise GeometryError("the axis is above all the metal. Check --axis")

    lines = {i for i in thin if abs((boxes[i - 1][0].start + boxes[i - 1][0].stop) / 2 - axis) < max(8, 0.03 * (axis - top))}
    if lines:
        notes.append("left out a line drawn along the axis")
    if specks:
        notes.append(f"left out {len(specks)} specks")
    keep = [i for i in parts if i not in lines and boxes[i - 1][0].start < axis]
    gone = np.isin(labels, sorted(specks | lines))
    if gone.any():
        ink = np.where(ndimage.binary_dilation(gone, iterations=2) & ~np.isin(labels, keep), 0.0, ink)
    if bottom > axis + 2 and axis < height:
        above, under = _halves(np.isin(labels, keep), axis)
        if under.any() and _agree(above, under) < 0.9:
            notes.append("the two halves differ, so only the upper one was used")

    # Loops around the metal, in pixels from the image's top left corner. The empty margin closes loops at the image's edge.
    row = int(np.ceil(axis))
    padded = np.pad(ink[:row], ((1, 1 if row >= height else 0), (1, 1)))
    if row < height:
        padded = np.vstack([padded, np.pad(ink[row:row + 1], ((0, 0), (1, 1)))])
    loops = [loop for loop in contour_generator(z=padded).lines(0.5) if len(loop) > 3 and np.allclose(loop[0], loop[-1])]
    outline = m3.CrossSection([np.stack([axis - (l[:, 1] - 0.5), l[:, 0] - 0.5], axis=1)[:-1] for l in loops])
    outline = outline.simplify(SMOOTH_PX)
    loops = [np.asarray(l) for l in outline.to_polygons()]
    if not loops:
        raise GeometryError("found no closed metal shape above the axis")
    points = np.concatenate(loops)
    if points[:, 0].min() <= 1.0:
        raise GeometryError("the metal touches the axis, so the bore is closed. Check --axis, leave the bore empty, "
                            "and use --invert if the metal is lighter than the background")

    by_length = length_mm / float(np.ptp(points[:, 1])) if length_mm else None
    by_width = od_mm / 2 / float(points[:, 0].max()) if od_mm else None
    scale = by_length or by_width
    if by_length and by_width:
        off = abs(by_length / by_width - 1)
        if off > 0.05:
            raise GeometryError(f"the length and the diameter give scales {100 * off:.0f} % apart. The drawing is stretched, or the axis is wrong")
        if off > 0.01:
            notes.append(f"the length and the diameter give scales {100 * off:.1f} % apart, and the length was used")
    if scale > COARSE_MM:
        notes.append(f"one pixel is {scale:.2f} mm, so small gaps and the bore are rough. Use a bigger image")

    _, pieces = ndimage.label(np.isin(labels, keep)[:row])
    _, gaps = ndimage.label(~np.pad(metal, 1))
    if max(pieces, gaps) > 40:
        notes.append("the metal is broken up into many small areas, which looks like hatching. Fill it with one solid color")
    elif pieces > 1:
        notes.append(f"the metal is {pieces} separate pieces. Remove labels, dimension lines and the bullet if they are drawn")

    rear = points[:, 1].min()
    outlines = [np.stack([(l[:, 1] - rear) * scale, l[:, 0] * scale], axis=1) for l in loops]
    return Section(outlines, float(np.ptp(points[:, 1])) * scale, 2 * float(points[:, 0].max()) * scale,
                   2 * float(points[:, 0].min()) * scale, scale, float(axis), path.name, notes)
