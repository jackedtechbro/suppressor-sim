"""Read a STEP file as one mesh in mm, with OpenCascade."""

import re
from pathlib import Path

import numpy as np

from ssim.geometry.mesh import UNITS, GeometryError, Mesh, from_solid, repair, to_solid

# How far a flat facet may sit from the true surface, and how far one may turn from the next.
DEFLECTION_MM = 0.02
ANGLE_RAD = 0.1
SEWING_MM = 0.01
# Exact joining gets slow with many solids. Past this the meshes are joined instead.
MAX_EXACT = 40
UNIT_NAMES = {"millimetre": "mm", "millimeter": "mm", "mm": "mm", "centimetre": "cm", "centimeter": "cm", "cm": "cm",
              "metre": "m", "meter": "m", "m": "m", "inch": "in", "in": "in"}


def _quiet() -> None:
    """OpenCascade prints to stdout, which would spoil --json."""
    from OCP.Message import Message
    messenger = Message.DefaultMessenger_s()
    for printer in list(messenger.Printers()):
        messenger.RemovePrinter(printer)


def _parts(shape, kind) -> list:
    from OCP.TopExp import TopExp_Explorer
    found, explorer = [], TopExp_Explorer(shape, kind)
    while explorer.More():
        found.append(explorer.Current())
        explorer.Next()
    return found


def _volume(shape) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, properties)
    return abs(properties.Mass())


def _soup(triangles: np.ndarray) -> Mesh:
    return Mesh(triangles.reshape(-1, 3), np.arange(3 * len(triangles)).reshape(-1, 3))


def _triangles(shape, deflection: float) -> np.ndarray:
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    def missing() -> bool:
        BRepMesh_IncrementalMesh(shape, deflection, False, ANGLE_RAD, True)
        return any(BRep_Tool.Triangulation_s(TopoDS.Face(f), TopLoc_Location()) is None for f in _parts(shape, TopAbs_FACE))

    if missing():
        # The mesher drops some valid cones, and takes the same surface as a NURBS.
        shape = BRepBuilderAPI_NurbsConvert(shape, True).Shape()
        if missing():
            raise GeometryError("a surface in the STEP file can't be meshed. Export it again, or export an STL")
    found = []
    for face in _parts(shape, TopAbs_FACE):
        place = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(TopoDS.Face(face), place)
        move = place.Transformation()
        matrix = np.array([[move.Value(i, j) for j in range(1, 5)] for i in range(1, 4)])
        nodes = np.array([(p.X(), p.Y(), p.Z()) for p in (mesh.Node(i) for i in range(1, mesh.NbNodes() + 1))])
        index = np.array([mesh.Triangle(i).Get() for i in range(1, mesh.NbTriangles() + 1)]) - 1
        if face.Orientation() == TopAbs_REVERSED:
            index = index[:, ::-1]
        found.append((nodes @ matrix[:, :3].T + matrix[:, 3])[index])
    return np.concatenate(found)


def _fuse(solids: list):
    """One shape from overlapping or touching solids, or None if OpenCascade can't."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.collections import List_TopoDS_Shape
    first, rest = List_TopoDS_Shape(), List_TopoDS_Shape()
    first.Append(solids[0])
    for solid in solids[1:]:
        rest.Append(solid)
    fuse = BRepAlgoAPI_Fuse()
    fuse.SetArguments(first)
    fuse.SetTools(rest)
    fuse.SetRunParallel(True)
    fuse.Build()
    if not fuse.IsDone():
        return None
    volumes = [_volume(s) for s in solids]
    joined = _volume(fuse.Shape())
    return fuse.Shape() if max(volumes) * 0.999 <= joined <= sum(volumes) * 1.001 else None


def _merge(solids: list, deflection: float) -> np.ndarray:
    """Join the meshes instead of the exact solids."""
    import manifold3d as m3
    ready = [to_solid(repair(_soup(_triangles(solid, deflection)))) for solid in solids]
    if any(solid is None for solid in ready):
        raise GeometryError("the solids in the STEP file can't be joined. Join them in the CAD program, or export an STL")
    return from_solid(m3.Manifold.batch_boolean(ready, m3.OpType.Add)).triangles


def read_step(path: Path, units: str | None = None) -> Mesh:
    """`units` replaces the length unit the file states. The mesh carries the unit used and what had to be done."""
    path, notes = Path(path), []
    with open(path, "rb") as file:
        if b"ISO-10303-21" not in file.read(4096):
            raise GeometryError(f"{path.name}: not a STEP file")
    try:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
        from OCP.collections import Sequence_TCollection_AsciiString
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPControl import STEPControl_Reader
        from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    except ImportError as error:
        raise GeometryError("STEP files need the cadquery-ocp-novtk package, which isn't installed here") from error

    _quiet()
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone or not reader.TransferRoots():
        raise GeometryError(f"{path.name}: can't read it as a STEP file")
    names = [Sequence_TCollection_AsciiString() for _ in range(3)]
    reader.FileUnits(*names)
    stated = {re.sub(r"[^a-z]", "", n.ToCString().lower()) for n in names[0]}
    known = {UNIT_NAMES[n] for n in stated if n in UNIT_NAMES}
    if units and len(known) != 1:
        raise GeometryError(f"{path.name}: it doesn't state one known length unit, so --units can't replace it")
    if len(stated) > 1:
        notes.append(f"it mixes length units ({', '.join(sorted(stated))}), and each part was read in its own")
    file_unit = next(iter(known)) if len(known) == 1 else "mm"
    # OpenCascade has already turned everything into mm.
    scale = UNITS[units] / UNITS[file_unit] if units else 1.0
    deflection = DEFLECTION_MM / scale

    shape = reader.OneShape()
    if shape is None or shape.IsNull() or not _parts(shape, TopAbs_FACE):
        raise GeometryError(f"{path.name}: no solid in it")
    solids = _parts(shape, TopAbs_SOLID)
    if not solids:
        sewing = BRepBuilderAPI_Sewing(SEWING_MM / scale)
        sewing.Add(shape)
        sewing.Perform()
        triangles = _triangles(sewing.SewedShape(), deflection)
        notes.append("it holds loose surfaces instead of a solid, so they were sewn together")
    elif len(solids) == 1:
        triangles = _triangles(solids[0], deflection)
    else:
        joined = _fuse(solids) if len(solids) <= MAX_EXACT else None
        triangles = _merge(solids, deflection) if joined is None else _triangles(joined, deflection)
        notes.append(f"it holds {len(solids)} solids, which were joined into one. "
                     "Leave out anything that isn't the part, such as a barrel or a bullet")
        whole = abs(_soup(triangles).volume)
        if sum(_volume(s) for s in solids) > 1.25 * whole:
            notes.append("its solids overlap heavily, so they may be versions of the same part. Export only one of them")
    mesh = _soup(triangles * scale)
    mesh.notes, mesh.units, mesh.solids = notes, units or file_unit, len(solids)
    return mesh
