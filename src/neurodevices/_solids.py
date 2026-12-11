"""Exact solids of any family's device (build123d / OpenCascade, the ``cad`` extra) and their
STEP file. Importing this module does not import build123d, the first call does."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO
from typing import TYPE_CHECKING, Any

from neurodevices._meshio import Material
from neurodevices._optional import b3d

if TYPE_CHECKING:
    from build123d import Compound, Solid

#: The time stamp written into every STEP header, so a rebuild is byte-identical.
STEP_TIMESTAMP = "1970-01-01T00:00:00"


class SolidNotBuildable(RuntimeError):
    """A device whose solids or STEP file cannot be made: a shape the code does not build (a
    lead's ``taper = "linear"`` marker piece) or an OpenCascade operation that fails on it. Any
    other exception is a fault in the code."""


@dataclass(frozen=True, eq=False)
class Body:
    """One named solid (or, for the insulation, a compound of solids) of a device."""

    #: A part kind of the device's family (a lead's :data:`~neurodevices.leads.mesh.PartKind`).
    kind: str
    #: The contact's number or the marker piece's place in the file; ``1`` for the insulation.
    index: int
    #: :func:`body_name`.
    name: str
    #: A build123d ``Solid``, or a ``Compound`` of solids for the insulation.
    shape: Solid | Compound
    #: Area of the faces the body shares with no other body: its part of the device's outer
    #: surface (for a contact, the surface that touches tissue), mm².
    outer_area: float

    @property
    def volume(self) -> float:
        """mm³."""
        return float(self.shape.volume)


def glue(shapes: Sequence[Any]) -> list[Any]:
    """``shapes`` (OCP solids that touch but do not overlap) split where they touch, so two
    neighbours share the faces between them; in the same order."""
    from OCP.BOPAlgo import BOPAlgo_Builder, BOPAlgo_GlueShift

    builder = BOPAlgo_Builder()
    for shape in shapes:
        builder.AddArgument(shape)
    builder.SetGlue(BOPAlgo_GlueShift)
    builder.SetRunParallel(False)
    builder.Perform()
    if builder.HasErrors():
        raise SolidNotBuildable("OpenCascade could not glue the bodies")
    out = []
    for shape in shapes:
        found = list(builder.Modified(shape))
        if len(found) > 1:
            raise SolidNotBuildable("gluing split one solid into several")
        out.append(found[0] if found else shape)
    return out


def outer_areas(solids: Sequence[Any]) -> list[float]:
    """For each glued OCP solid, the area of its faces no other solid shares."""
    faces = [b3d().Solid(solid).faces() for solid in solids]
    owners: dict[Any, int] = {}
    for mine in faces:
        for face in set(mine):  # a shape is equal to another when they are the same face
            owners[face] = owners.get(face, 0) + 1
    return [sum(face.area for face in set(mine) if owners[face] == 1) for mine in faces]


def _xde(name: str, bodies: Sequence[Body], materials: Mapping[str, Material]) -> Any:
    """An XCAF document: an assembly ``name`` with one named, coloured part per body, in
    order. The colour is the GLB's (``materials`` by kind, linear RGB); STEP files carry it as
    sRGB."""
    from OCP.Quantity import Quantity_Color, Quantity_TypeOfColor
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    app = XCAFApp_Application.GetApplication_s()
    app.NewDocument(TCollection_ExtendedString("MDTV-XCAF"), doc)
    app.InitDocument(doc)
    XCAFDoc_DocumentTool.SetLengthUnit_s(doc, 0.001)
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    colours = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    shapes.SetAutoNaming_s(False)
    root = shapes.NewShape()
    TDataStd_Name.Set_s(root, TCollection_ExtendedString(name))
    for body in bodies:
        r, g, b, _ = materials[body.kind][0]
        colour = Quantity_Color(r, g, b, Quantity_TypeOfColor.Quantity_TOC_RGB)
        part = shapes.AddShape(body.shape.wrapped, False)
        TDataStd_Name.Set_s(part, TCollection_ExtendedString(body.name))
        colours.SetColor(part, colour, XCAFDoc_ColorType.XCAFDoc_ColorGen)
        component = shapes.AddComponent(root, part, TopLoc_Location())
        TDataStd_Name.Set_s(component, TCollection_ExtendedString(body.name))
    shapes.UpdateAssemblies()
    return doc


def solids_step_bytes(
    name: str,
    bodies: Sequence[Body],
    colours: Mapping[str, Material],
    noun: str,
) -> bytes:
    """The STEP file (AP214, mm) of a device's ``bodies``: an assembly ``name`` with one named
    component per body, in order, coloured by kind (``colours``). ``noun`` names the device in
    errors.

    The same bodies give the same bytes: the header's time stamp is :data:`STEP_TIMESTAMP`, and
    the data section is rewritten into a fixed form (:func:`_canonical_data`): one entity per
    line, reals to :data:`STEP_DIGITS` significant digits."""
    b3d()
    from OCP.APIHeaderSection import APIHeaderSection_MakeHeader
    from OCP.IFSelect import IFSelect_ReturnStatus
    from OCP.Interface import Interface_Static
    from OCP.Message import Message, Message_Gravity
    from OCP.STEPCAFControl import STEPCAFControl_Controller, STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_Controller, STEPControl_StepModelType
    from OCP.TCollection import TCollection_HAsciiString
    from OCP.XSControl import XSControl_WorkSession

    doc = _xde(name, bodies, colours)
    for printer in Message.DefaultMessenger_s().Printers():
        printer.SetTraceLevel(Message_Gravity.Message_Fail)
    STEPCAFControl_Controller.Init_s()
    STEPControl_Controller.Init_s()
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 1)
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    writer = STEPCAFControl_Writer(XSControl_WorkSession(), False)
    writer.SetColorMode(True)
    writer.SetNameMode(True)
    writer.SetLayerMode(False)
    if not writer.Transfer(doc, STEPControl_StepModelType.STEPControl_AsIs):
        raise SolidNotBuildable(f"OpenCascade could not convert {noun} {name!r} to STEP")
    header = APIHeaderSection_MakeHeader(writer.Writer().Model())
    header.SetName(TCollection_HAsciiString(name))
    header.SetTimeStamp(TCollection_HAsciiString(STEP_TIMESTAMP))
    header.SetOriginatingSystem(TCollection_HAsciiString("neurodevices"))
    buffer = BytesIO()
    if writer.WriteStream(buffer) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise SolidNotBuildable(f"OpenCascade could not write {noun} {name!r} as STEP")
    head, data = buffer.getvalue().split(b"\nDATA;\n", 1)
    return head + b"\nDATA;\n" + _canonical_data(data)


#: Significant digits of every real in the STEP file. OpenCascade's results differ from run to
#: run in the last bits (and 0 comes out as 1e-33 now and then); 10 digits are 1e-8 mm at
#: 100 mm, below the kernel's 1e-7 mm tolerance.
STEP_DIGITS = 10

_ENTITY = re.compile(rb"#(\d+)\s*=\s*((?:[^;']|'(?:[^']|'')*')*);")
#: A quoted string (kept), an entity reference, a real number, or white space (dropped).
_TOKEN = re.compile(rb"'(?:[^']|'')*'|#(\d+)|(-?\d+\.\d*(?:E[-+]?\d+)?)|\s+")
_PRESENTATION = b"MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION"
_NAUO = re.compile(rb"^NEXT_ASSEMBLY_USAGE_OCCURRENCE\('\d+'")


def _real(text: bytes) -> bytes:
    value = float(text)
    if abs(value) < 10.0**-STEP_DIGITS:
        return b"0."
    mantissa, _, exponent = f"{value:.{STEP_DIGITS}G}".partition("E")
    if "." not in mantissa:
        mantissa += "."
    return (mantissa + ("E" + exponent if exponent else "")).encode("ascii")


def _canonical_data(data: bytes) -> bytes:
    """``data``, a STEP DATA section as OpenCascade writes it, in a form that does not change
    from run to run: one entity per line, reals to :data:`STEP_DIGITS` digits, the assembly's
    occurrence ids counted from 1, and the colour entities in a fixed order.

    OpenCascade numbers the geometry in a fixed order but groups and orders the colour entities
    (from the first ``MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION`` to the end) by
    memory address. They are renumbered depth first from their roots, the roots and each
    presentation's set of styled items sorted by content. Raises ``RuntimeError`` when the
    section is not laid out that way, or when the result does not hold the same number of
    entities of each type.
    """
    out = _renumber(data)
    if _entity_types(out) != _entity_types(data):
        raise RuntimeError("STEP canonicalisation changed the entities' types")
    return out


#: The start of an entity (``#12 = ``) at the start of a line, and its type: the name before
#: ``(``; for a complex entity (``#12 = ( A() B() )``) ``(`` and its first part's name.
_ENTITY_START = re.compile(rb"^#\d+\s*=\s*(\(?)\s*([A-Z0-9_]*)", re.MULTILINE)


def _entity_types(data: bytes) -> Counter[bytes]:
    """How many entities of each type ``data`` holds, read line by line (not by
    :data:`_ENTITY`)."""
    return Counter(m.group(1) + m.group(2) for m in _ENTITY_START.finditer(data))


def _renumber(data: bytes) -> bytes:
    entities: dict[int, bytes] = {}
    for m in _ENTITY.finditer(data):
        entities[int(m.group(1))] = _TOKEN.sub(
            lambda t: (
                t.group()
                if t.group().startswith((b"'", b"#"))
                else _real(t.group())
                if t.group(2)
                else b""
            ),
            m.group(2),
        )
    count = iter(range(1, len(entities) + 1))
    for number, text in entities.items():
        if _NAUO.match(text):
            entities[number] = _NAUO.sub(
                lambda _: b"NEXT_ASSEMBLY_USAGE_OCCURRENCE('%d'" % next(count), text
            )

    def refs(text: bytes) -> list[int]:
        return [int(t.group(1)) for t in _TOKEN.finditer(text) if t.group(1)]

    numbers = sorted(entities)
    if numbers != list(range(1, len(numbers) + 1)):
        raise RuntimeError("unexpected STEP layout: entities are not numbered 1..n")
    first = next((n for n in numbers if entities[n].startswith(_PRESENTATION)), len(numbers) + 1)
    if any(r >= first for n in numbers[: first - 1] for r in refs(entities[n])):
        raise RuntimeError("unexpected STEP layout: geometry refers to a colour entity")

    signatures: dict[int, bytes] = {}

    def signature(number: int) -> bytes:
        """The entity's content with each colour entity it refers to spelled out."""
        if number < first:
            return b"#%d" % number
        if number not in signatures:
            signatures[number] = (
                b"{"
                + _TOKEN.sub(
                    lambda t: signature(int(t.group(1))) if t.group(1) else t.group(),
                    entities[number],
                )
                + b"}"
            )
        return signatures[number]

    tail = numbers[first - 1 :]
    referenced = {r for n in tail for r in refs(entities[n])}
    order = {n: n for n in numbers[: first - 1]}

    def visit(number: int) -> None:
        if number in order:
            return
        order[number] = len(order) + 1
        children = refs(entities[number])
        if entities[number].startswith(_PRESENTATION):
            children.sort(key=signature)
        for child in children:
            visit(child)

    for root in sorted((n for n in tail if n not in referenced), key=signature):
        visit(root)
    if len(order) != len(numbers):
        raise RuntimeError("unexpected STEP layout: a colour entity is unreachable")

    lines = []
    for number in sorted(numbers, key=order.__getitem__):
        text = _TOKEN.sub(
            lambda t: b"#%d" % order[int(t.group(1))] if t.group(1) else t.group(),
            entities[number],
        )
        if text.startswith(_PRESENTATION):  # its styled items are a set: list them in order
            inner = re.search(rb"\(((?:#\d+,?)+)\)", text)
            if inner is None:
                raise RuntimeError("unexpected STEP layout: a presentation without items")
            items = sorted(int(x) for x in re.findall(rb"\d+", inner.group(1)))
            listed = b",".join(b"#%d" % i for i in items)
            text = text[: inner.start(1)] + listed + text[inner.end(1) :]
        lines.append(b"#%d = %s;\n" % (order[number], text))
    return b"".join(lines) + data[data.rindex(b"ENDSEC;") :]
