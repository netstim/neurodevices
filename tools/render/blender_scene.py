"""Runs inside Blender: builds the scene of a render job and renders it with Cycles.

``blender -b --factory-startup --python-exit-code 1 -P blender_scene.py -- JOB.json``

The job (written by ``render.py``, computed in ``scene.py``) names the lead's mesh (a GLB of its
outer skin, one node per part named ``"<kind> <index>"``), the views with their lead and camera
matrices, and where the pictures go. Every picture is a PNG with alpha: the lead and its shadow
on a transparent background; ``render.py`` puts them on a backdrop and encodes the turntable.
Everything in the scene is built here, from code: materials, lights, ground. Lengths are mm.

A job's ``arrays`` (cortical arrays, ``array_scene.py``) are drawn the same way, from a GLB of
parts ``"contact <n>"`` and ``"sheet"``, each view naming its mesh: the contacts in their metal,
the sheet as translucent silicone. A job's ``coils`` (``coil_scene.py``) likewise, from parts
``"winding <n>"`` and ``"casing"`` (``"casing <n>"``): copper rings in a see-through casing.
"""

from __future__ import annotations

import json
import math
import struct
import sys
import time
from pathlib import Path
from typing import Any

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

# --- the lead's mesh --------------------------------------------------------------------------

_COMPONENTS = {5123: "<u2", 5125: "<u4", 5126: "<f4"}


def read_glb(path: Path) -> list[tuple[str, np.ndarray, np.ndarray]]:
    """``(name, vertices (N, 3), triangles (M, 3))`` of each mesh node of a GLB file written
    by ``neurodevices.leads.export.glb_bytes``."""
    data = path.read_bytes()
    json_length = struct.unpack_from("<I", data, 12)[0]
    document = json.loads(data[20 : 20 + json_length])
    blob = data[20 + json_length + 8 :]

    def accessor(i: int) -> np.ndarray:
        a = document["accessors"][i]
        view = document["bufferViews"][a["bufferView"]]
        dtype = _COMPONENTS[a["componentType"]]
        width = 3 if a["type"] == "VEC3" else 1
        start = view.get("byteOffset", 0)
        values: np.ndarray = np.frombuffer(blob, np.dtype(dtype), a["count"] * width, start)
        return values.reshape(-1, width)

    nodes = []
    for node in document["nodes"]:
        if "mesh" not in node:
            continue
        primitive = document["meshes"][node["mesh"]]["primitives"][0]
        vertices = accessor(primitive["attributes"]["POSITION"]).astype(np.float64)
        triangles = accessor(primitive["indices"]).reshape(-1, 3).astype(np.int64)
        nodes.append((node["name"], vertices, triangles))
    return nodes


def lead_object(
    mesh_path: Path,
    stripes: list[int],
    look: str,
    radius: float,
    overrides: dict[str, dict[str, Any]],
) -> Any:
    """One object for the whole skin, a material slot per part kind; coincident corners
    welded, shaded smooth, edges sharper than 30 deg kept sharp (contact steps, tip caps)."""
    vertices, faces, slots = [], [], []
    offset = 0
    for name, v, t in read_glb(mesh_path):
        kind, index = name.split()
        slot = SLOTS.index("stripe" if kind == "marker" and int(index) in stripes else kind)
        vertices.append(v)
        faces.append(t + offset)
        slots.append(np.full(len(t), slot))
        offset += len(v)
    mesh = bpy.data.meshes.new("lead")
    mesh.from_pydata(np.concatenate(vertices).tolist(), [], np.concatenate(faces).tolist())
    mesh.polygons.foreach_set("material_index", np.concatenate(slots).astype(np.int32))
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bm.to_mesh(mesh)
    bm.free()
    mesh.shade_smooth()
    mesh.set_sharp_from_angle(angle=math.radians(30.0))
    obj = bpy.data.objects.new("lead", mesh)
    for kind in SLOTS:
        material = MATERIALS[kind](look, radius)
        bsdf = material.node_tree.nodes["Principled BSDF"]
        for key, value in overrides.get(kind, {}).items():
            bsdf.inputs[key].default_value = value
        mesh.materials.append(material)
    bpy.context.scene.collection.objects.link(obj)
    return obj


# --- materials --------------------------------------------------------------------------------


def _principled(name: str, **inputs: Any) -> tuple[Any, Any]:
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    bsdf = material.node_tree.nodes["Principled BSDF"]
    for key, value in inputs.items():
        bsdf.inputs[key.replace("_", " ")].default_value = value
    return material, bsdf


def _radial_tangent(material: Any, bsdf: Any) -> None:
    """Brushing round the lead: the tangent runs about the lead's axis (object z)."""
    tangent = material.node_tree.nodes.new("ShaderNodeTangent")
    tangent.direction_type = "RADIAL"
    tangent.axis = "Z"
    material.node_tree.links.new(tangent.outputs["Tangent"], bsdf.inputs["Tangent"])


def _srgb(r: int, g: int, b: int) -> tuple[float, float, float, float]:
    def linear(c: float) -> float:
        c /= 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return (linear(r), linear(g), linear(b), 1.0)


#: The viewers' marker colour, a muted brass.
MARKER_SRGB = (196, 160, 92)


DARK = "studio-dark"


def contact_material(look: str, radius: float) -> Any:
    """Platinum-iridium, slightly brushed round the lead; on the dark look brighter, mirroring a
    bright surround with a few soft dark bands."""
    dark = look == DARK
    material, bsdf = _principled(
        "contact",
        Base_Color=(0.86, 0.85, 0.83, 1.0) if dark else (0.72, 0.69, 0.64, 1.0),
        Metallic=1.0,
        Roughness=0.16 if dark else 0.14,
        Anisotropic=0.3 if dark else 0.5,
    )
    _radial_tangent(material, bsdf)
    return material


def marker_material(look: str, radius: float) -> Any:
    """A metal band under a clear polymer layer: brass metal with a glossy coat."""
    material, _ = _principled(
        "marker",
        Base_Color=_srgb(*MARKER_SRGB),
        Metallic=1.0,
        Roughness=0.3,
        Coat_Weight=1.0,
        Coat_Roughness=0.08,
        Coat_IOR=1.5,
    )
    return material


def stripe_material(look: str, radius: float) -> Any:
    """A marker printed on the insulation: brass-coloured ink, no metal."""
    material, _ = _principled(
        "stripe", Base_Color=_srgb(*MARKER_SRGB), Metallic=0.0, Roughness=0.35
    )
    return material


def insulation_material(look: str, radius: float) -> Any:
    """Translucent polyurethane: light scatters inside the skin, a glossy surface; on the dark
    look a pale blue-grey under a thin clear coat, scattering over a depth that scales with the
    lead's ``radius`` (so a thin wire looks like the same polymer as a thick lead)."""
    if look == DARK:
        material, _ = _principled(
            "insulation",
            Base_Color=(0.08, 0.10, 0.13, 1.0),
            Roughness=0.3,
            IOR=1.5,
            Subsurface_Weight=1.0,
            Subsurface_Radius=(0.9, 1.0, 1.15),
            Subsurface_Scale=0.3 * radius,
            Coat_Weight=0.5,
            Coat_Roughness=0.1,
            Coat_IOR=1.5,
        )
        return material
    material, _ = _principled(
        "insulation",
        Base_Color=(0.42, 0.55, 0.68, 1.0),
        Roughness=0.08,
        IOR=1.5,
        Subsurface_Weight=1.0,
        Subsurface_Radius=(0.8, 0.9, 1.0),
        Subsurface_Scale=0.3,
    )
    return material


SLOTS = ["contact", "marker", "stripe", "insulation"]
MATERIALS = {
    "contact": contact_material,
    "marker": marker_material,
    "stripe": stripe_material,
    "insulation": insulation_material,
}


# --- cortical arrays --------------------------------------------------------------------------


def array_object(
    mesh_path: Path, metal: str, look: str, thickness: float, overrides: dict[str, dict[str, Any]]
) -> Any:
    """One object for the array, a material slot for the contacts and one for the sheet;
    coincident corners welded, smooth shading, edges sharper than 30 deg kept sharp (the sheet's
    rim, the contacts' edges)."""
    vertices, faces, slots = [], [], []
    offset = 0
    for name, v, t in read_glb(mesh_path):
        vertices.append(v)
        faces.append(t + offset)
        slots.append(np.full(len(t), ARRAY_SLOTS.index(name.split()[0])))
        offset += len(v)
    mesh = bpy.data.meshes.new("array")
    mesh.from_pydata(np.concatenate(vertices).tolist(), [], np.concatenate(faces).tolist())
    mesh.polygons.foreach_set("material_index", np.concatenate(slots).astype(np.int32))
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bm.to_mesh(mesh)
    bm.free()
    mesh.shade_smooth()
    mesh.set_sharp_from_angle(angle=math.radians(30.0))
    obj = bpy.data.objects.new("array", mesh)
    for kind, material in (
        ("contact", array_contact_material(metal, look)),
        ("sheet", silicone_material(look, thickness)),
    ):
        bsdf = material.node_tree.nodes["Principled BSDF"]
        for key, value in overrides.get(kind, {}).items():
            bsdf.inputs[key].default_value = value
        mesh.materials.append(material)
    bpy.context.scene.collection.objects.link(obj)
    return obj


ARRAY_SLOTS = ["contact", "sheet"]


def array_contact_material(metal: str, look: str) -> Any:
    """A flat disc of platinum (the alloys alike) or stainless steel, polished; stainless steel
    greyer and a little rougher."""
    dark = look == DARK
    if metal == "stainless":
        material, _ = _principled(
            "contact", Base_Color=(0.55, 0.56, 0.57, 1.0), Metallic=1.0, Roughness=0.22
        )
        return material
    material, _ = _principled(
        "contact",
        Base_Color=(0.86, 0.85, 0.83, 1.0),
        Metallic=1.0,
        Roughness=0.16 if dark else 0.14,
    )
    return material


#: The silicone's milkiness: the share of light a face of the sheet scatters, seen square on
#: and seen at a grazing angle (more silicone along the ray, and the cut edge).
SILICONE_HAZE = (0.05, 0.45)
#: The share of light the sheet keeps from the ground: a faint shadow.
SILICONE_SHADOW = 0.12


def silicone_material(look: str, thickness: float) -> Any:
    """Clear medical silicone, a little milky: a smooth transmissive surface (the discs under
    the rim and the backdrop show through it) mixed with a white diffuse scatter that grows
    towards grazing angles (:data:`SILICONE_HAZE`), so the sheet reads as a thin clear film and
    its cut edge as denser. Light passes it to the ground with a faint shadow."""
    material, bsdf = _principled(
        "sheet",
        Base_Color=(1.0, 1.0, 1.0, 1.0),
        Roughness=0.1,
        IOR=1.41,
        Specular_IOR_Level=0.8,
        Transmission_Weight=1.0,
    )
    nodes, links = material.node_tree.nodes, material.node_tree.links
    output = nodes["Material Output"]
    milk = nodes.new("ShaderNodeBsdfDiffuse")
    milk.inputs["Color"].default_value = (0.92, 0.93, 0.95, 1.0)
    facing = nodes.new("ShaderNodeLayerWeight")
    facing.inputs["Blend"].default_value = 0.5
    haze = nodes.new("ShaderNodeMapRange")
    haze.inputs["To Min"].default_value, haze.inputs["To Max"].default_value = SILICONE_HAZE
    links.new(facing.outputs["Facing"], haze.inputs["Value"])
    surface = nodes.new("ShaderNodeMixShader")
    links.new(haze.outputs["Result"], surface.inputs["Fac"])
    links.new(bsdf.outputs["BSDF"], surface.inputs[1])
    links.new(milk.outputs["BSDF"], surface.inputs[2])
    # Shadow rays pass (Cycles would stop them at a transmissive surface), all but a little.
    path = nodes.new("ShaderNodeLightPath")
    clear = nodes.new("ShaderNodeBsdfTransparent")
    keep = 1.0 - SILICONE_SHADOW
    clear.inputs["Color"].default_value = (keep, keep, keep, 1.0)
    mix = nodes.new("ShaderNodeMixShader")
    links.new(path.outputs["Is Shadow Ray"], mix.inputs["Fac"])
    links.new(surface.outputs["Shader"], mix.inputs[1])
    links.new(clear.outputs["BSDF"], mix.inputs[2])
    links.new(mix.outputs["Shader"], output.inputs["Surface"])
    return material


# --- TMS coils --------------------------------------------------------------------------------

COIL_SLOTS = ["winding", "casing"]


def coil_object(mesh_path: Path, look: str, overrides: dict[str, dict[str, Any]]) -> Any:
    """One object for the coil's schematic, a material slot for the rings and one for the
    casing; flat shading where the edges are sharper than 30 deg (the box, the rims)."""
    vertices, faces, slots = [], [], []
    offset = 0
    for name, v, t in read_glb(mesh_path):
        vertices.append(v)
        faces.append(t + offset)
        slots.append(np.full(len(t), COIL_SLOTS.index(name.split()[0])))
        offset += len(v)
    mesh = bpy.data.meshes.new("coil")
    mesh.from_pydata(np.concatenate(vertices).tolist(), [], np.concatenate(faces).tolist())
    mesh.polygons.foreach_set("material_index", np.concatenate(slots).astype(np.int32))
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bm.to_mesh(mesh)
    bm.free()
    mesh.shade_smooth()
    mesh.set_sharp_from_angle(angle=math.radians(30.0))
    obj = bpy.data.objects.new("coil", mesh)
    for kind, material in (
        ("winding", copper_material(look)),
        ("casing", casing_material(look)),
    ):
        bsdf = material.node_tree.nodes.get("Principled BSDF")
        for key, value in overrides.get(kind, {}).items():
            if bsdf is not None:
                bsdf.inputs[key].default_value = value
        mesh.materials.append(material)
    bpy.context.scene.collection.objects.link(obj)
    return obj


#: Copper (linear RGB), a little warmer than measured copper so it reads as copper through the
#: casing's tint.
COPPER = (0.93, 0.50, 0.32, 1.0)


def copper_material(look: str) -> Any:
    """The winding: a flat copper ring, satin. The schematic stands for the winding pack, so no
    turns or conductor texture."""
    material, _ = _principled("winding", Base_Color=COPPER, Metallic=1.0, Roughness=0.4)
    return material


#: The casing per look: (what passes through it, the haze colour, the haze seen square on and
#: at a grazing angle, its shadow). Smoked on the dark look, frosted on the light one.
CASING = {
    DARK: ((0.82, 0.84, 0.88), (0.30, 0.32, 0.36), (0.02, 0.45), 0.25),
    "studio-light": ((0.93, 0.94, 0.96), (0.92, 0.93, 0.95), (0.03, 0.5), 0.2),
}


def casing_material(look: str) -> Any:
    """The casing as a volume to see through, not its real shell: a tinted transparent
    surface (no refraction, so the rings inside stay where they are) with a clear-coat
    reflection and a haze that grows towards grazing angles, so the walls seen edge-on, and
    with them the outline, read denser. Shadow rays pass all but :data:`CASING`'s share."""
    tint, haze_colour, haze, shadow = CASING[look]
    material = bpy.data.materials.new("casing")
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.remove(nodes["Principled BSDF"])
    output = nodes["Material Output"]
    clear = nodes.new("ShaderNodeBsdfTransparent")
    clear.inputs["Color"].default_value = (*tint, 1.0)
    milk = nodes.new("ShaderNodeBsdfDiffuse")
    milk.inputs["Color"].default_value = (*haze_colour, 1.0)
    facing = nodes.new("ShaderNodeLayerWeight")
    facing.inputs["Blend"].default_value = 0.5
    amount = nodes.new("ShaderNodeMapRange")
    # The haze starts at a third of the way to grazing: the face seen from above stays clear.
    amount.inputs["From Min"].default_value = 0.35
    amount.inputs["To Min"].default_value, amount.inputs["To Max"].default_value = haze
    links.new(facing.outputs["Facing"], amount.inputs["Value"])
    body = nodes.new("ShaderNodeMixShader")
    links.new(amount.outputs["Result"], body.inputs["Fac"])
    links.new(clear.outputs["BSDF"], body.inputs[1])
    links.new(milk.outputs["BSDF"], body.inputs[2])
    gloss = nodes.new("ShaderNodeBsdfGlossy")
    gloss.inputs["Roughness"].default_value = 0.06
    gloss.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    fresnel = nodes.new("ShaderNodeFresnel")
    fresnel.inputs["IOR"].default_value = 1.5
    surface = nodes.new("ShaderNodeMixShader")
    links.new(fresnel.outputs["Fac"], surface.inputs["Fac"])
    links.new(body.outputs["Shader"], surface.inputs[1])
    links.new(gloss.outputs["BSDF"], surface.inputs[2])
    path = nodes.new("ShaderNodeLightPath")
    through = nodes.new("ShaderNodeBsdfTransparent")
    keep = 1.0 - shadow
    through.inputs["Color"].default_value = (keep, keep, keep, 1.0)
    mix = nodes.new("ShaderNodeMixShader")
    links.new(path.outputs["Is Shadow Ray"], mix.inputs["Fac"])
    links.new(surface.outputs["Shader"], mix.inputs[1])
    links.new(through.outputs["BSDF"], mix.inputs[2])
    links.new(mix.outputs["Shader"], output.inputs["Surface"])
    return material


# --- studio -----------------------------------------------------------------------------------


def area_light(
    name: str,
    target: Vector,
    offset: Vector,
    size: tuple[float, float],
    radiance: float,
    shadow: bool = True,
) -> Any:
    """A rectangle at ``target + offset`` facing ``target``, its long side along world x (the
    lead's axis) where it can be; ``radiance`` per unit area, so the look does not depend on the
    scene's scale."""
    data = bpy.data.lights.new(name, "AREA")
    data.shape = "RECTANGLE"
    data.size, data.size_y = size
    data.energy = radiance * size[0] * size[1]
    data.use_shadow = shadow
    obj = bpy.data.objects.new(name, data)
    z = offset.normalized()
    x = Vector((1.0, 0.0, 0.0))
    x = (x - z * x.dot(z)).normalized() if abs(x.dot(z)) < 0.99 else Vector((0.0, 1.0, 0.0))
    y = z.cross(x)
    obj.matrix_world = Matrix(
        ((x[0], y[0], z[0], 0.0), (x[1], y[1], z[1], 0.0), (x[2], y[2], z[2], 0.0), (0, 0, 0, 1))
    )
    obj.location = target + offset
    obj.visible_camera = False
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _world(bottom: float, top: float, camera: tuple[float, float] | None = None) -> None:
    """A world brighter above than below (``bottom``..``top`` strength), so metal shows a
    horizon; with ``camera`` the camera sees a separate gradient from the picture's bottom to its
    top instead (the dark look's backdrop beyond the ground)."""
    world = bpy.data.worlds.new("studio")
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    coords = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    ramp = nodes.new("ShaderNodeMapRange")
    ramp.inputs["From Min"].default_value = -0.3
    ramp.inputs["From Max"].default_value = 0.8
    ramp.inputs["To Min"].default_value = bottom
    ramp.inputs["To Max"].default_value = top
    links.new(coords.outputs["Generated"], split.inputs["Vector"])
    links.new(split.outputs["Z"], ramp.inputs["Value"])
    background = nodes["Background"]
    background.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    if camera is None:
        links.new(ramp.outputs["Result"], background.inputs["Strength"])
    else:
        screen = nodes.new("ShaderNodeSeparateXYZ")
        links.new(coords.outputs["Window"], screen.inputs["Vector"])
        seen = nodes.new("ShaderNodeMapRange")
        seen.inputs["To Min"].default_value, seen.inputs["To Max"].default_value = camera
        links.new(screen.outputs["Y"], seen.inputs["Value"])
        path = nodes.new("ShaderNodeLightPath")
        mix = nodes.new("ShaderNodeMix")
        mix.data_type = "FLOAT"
        links.new(path.outputs["Is Camera Ray"], mix.inputs["Factor"])
        links.new(ramp.outputs["Result"], mix.inputs["A"])
        links.new(seen.outputs["Result"], mix.inputs["B"])
        links.new(mix.outputs["Result"], background.inputs["Strength"])
    bpy.context.scene.world = world


def _ground(target: Vector, scale: float) -> Any:
    bpy.ops.mesh.primitive_plane_add(size=40.0 * scale, location=(target.x, target.y, 0.0))
    ground = bpy.context.active_object
    ground.name = "ground"
    return ground


def studio_light(target: Vector, scale: float, camera: Vector) -> None:
    """Soft studio light round the framed stretch: a large soft box above, long strips behind
    and in front of the lead for highlights along it, a weak card behind the camera, a dim grey
    world; a ground that only catches the shadow."""
    s = scale
    area_light("key", target, Vector((-0.25 * s, -0.45 * s, 1.1 * s)), (2.4 * s, 0.9 * s), 9.0)
    area_light(
        "rim", target, Vector((0.0, 0.9 * s, 0.35 * s)), (4.0 * s, 0.12 * s), 30.0, shadow=False
    )
    area_light(
        "front", target, Vector((0.1 * s, -1.0 * s, 0.25 * s)), (4.0 * s, 0.1 * s), 30.0,
        shadow=False,
    )  # fmt: skip
    # A weak card behind the camera: what the metal facing the camera mirrors. Kept dim, so
    # the metal shows a dark band between the strips.
    behind = (camera - target).normalized() * 1.5 * s
    area_light("card", target, behind, (2.5 * s, 1.2 * s), 0.35, shadow=False)
    _world(0.01, 0.4)
    ground = _ground(target, s)
    ground.is_shadow_catcher = True
    material, _ = _principled("ground", Base_Color=(0.25, 0.25, 0.25, 1.0), Roughness=0.6)
    ground.data.materials.append(material)


#: The dark look's surround as seen in reflections: ``(z of the direction, strength)`` stops,
#: linear between them. Bright above the horizon with three soft, narrow, not black bands, so
#: metal reads bright with a few darker bands for form.
DARK_SURROUND = (
    (-1.0, 0.02), (-0.02, 0.02), (0.03, 0.2), (0.08, 0.2), (0.16, 1.4), (0.26, 1.4),
    (0.32, 0.4), (0.38, 0.4), (0.46, 1.6), (0.55, 1.6), (0.62, 0.35), (0.68, 0.35),
    (0.78, 2.0), (1.0, 2.0),
)  # fmt: skip


def _surround(stops: tuple[tuple[float, float], ...]) -> None:
    """A world whose strength follows ``stops`` over the height (z) of the direction."""
    world = bpy.data.worlds.new("surround")
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    coords = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coords.outputs["Generated"], split.inputs["Vector"])
    curve = nodes.new("ShaderNodeFloatCurve")
    mapping = curve.mapping
    mapping.clip_min_x, mapping.clip_max_x = -1.0, 1.0
    mapping.clip_min_y, mapping.clip_max_y = 0.0, 10.0
    mapping.use_clip = False
    points = mapping.curves[0].points
    while len(points) < len(stops):
        points.new(0.0, 0.0)
    for point, (x, y) in zip(points, stops, strict=True):
        point.location = (x, y)
        point.handle_type = "VECTOR"
    mapping.update()
    curve.inputs["Factor"].default_value = 1.0
    links.new(split.outputs["Z"], curve.inputs["Value"])
    background = nodes["Background"]
    background.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(curve.outputs["Value"], background.inputs["Strength"])
    bpy.context.scene.world = world


def studio_dark(target: Vector, scale: float, camera: Vector) -> None:
    """A bright surround with three soft darker bands (:data:`DARK_SURROUND`) for the metal to
    mirror, a soft box above for the shadow, a strip behind for a rim; the ground only catches
    the shadow and ``render.py`` puts the picture on a dark backdrop."""
    s = scale
    area_light("key", target, Vector((-0.2 * s, -0.3 * s, 1.4 * s)), (2.0 * s, 0.8 * s), 14.0)
    area_light(
        "rim", target, Vector((0.0, 1.0 * s, 0.45 * s)), (8.0 * s, 0.1 * s), 25.0, shadow=False
    )
    _surround(DARK_SURROUND)
    ground = _ground(target, s)
    ground.is_shadow_catcher = True
    # Not seen by the camera (a shadow catcher on a transparent film), only in the metal's
    # lower half, which it keeps from going flat dark.
    material, _ = _principled("ground", Base_Color=(0.07, 0.07, 0.075, 1.0), Roughness=0.6)
    ground.data.materials.append(material)


STUDIOS = {"studio-light": studio_light, DARK: studio_dark}


def _glow_world(
    base: tuple[float, float], mirrored: tuple[float, float], spot: Vector, strength: float,
    width: float, mirrored_gain: float,
) -> None:  # fmt: skip
    """A world from ``base[0]`` (below the horizon) to ``base[1]`` (straight up) as light, and
    from ``mirrored[0]`` to ``mirrored[1]`` as seen in reflections (so metal reads bright while
    the silicone's haze, lit by the dimmer ``base``, stays clear); both with a soft bright patch
    of ``strength`` round the direction ``spot``, fading out over ``width`` (cosine of the angle
    from ``spot`` where it is gone), ``mirrored_gain`` times as bright in reflections. A flat
    array mirrors the patch's soft edge as a gradient."""
    world = bpy.data.worlds.new("glow")
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    coords = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coords.outputs["Generated"], split.inputs["Vector"])
    path = nodes.new("ShaderNodeLightPath")
    low, high = nodes.new("ShaderNodeMix"), nodes.new("ShaderNodeMix")
    for mix, a, b in ((low, base[0], mirrored[0]), (high, base[1], mirrored[1])):
        mix.data_type = "FLOAT"
        mix.inputs["A"].default_value, mix.inputs["B"].default_value = a, b
        links.new(path.outputs["Is Glossy Ray"], mix.inputs["Factor"])
    height = nodes.new("ShaderNodeMapRange")
    height.inputs["From Min"].default_value, height.inputs["From Max"].default_value = -0.2, 1.0
    links.new(low.outputs["Result"], height.inputs["To Min"])
    links.new(high.outputs["Result"], height.inputs["To Max"])
    links.new(split.outputs["Z"], height.inputs["Value"])
    dot = nodes.new("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    dot.inputs[1].default_value = tuple(spot.normalized())
    links.new(coords.outputs["Generated"], dot.inputs[0])
    patch = nodes.new("ShaderNodeMapRange")
    patch.interpolation_type = "SMOOTHSTEP"
    patch.inputs["From Min"].default_value = width
    patch.inputs["From Max"].default_value = 1.0
    patch.inputs["To Max"].default_value = strength
    links.new(dot.outputs["Value"], patch.inputs["Value"])
    gain = nodes.new("ShaderNodeMix")
    gain.data_type = "FLOAT"
    gain.inputs["A"].default_value, gain.inputs["B"].default_value = 1.0, mirrored_gain
    links.new(path.outputs["Is Glossy Ray"], gain.inputs["Factor"])
    bright = nodes.new("ShaderNodeMath")
    bright.operation = "MULTIPLY"
    links.new(patch.outputs["Result"], bright.inputs[0])
    links.new(gain.outputs["Result"], bright.inputs[1])
    add = nodes.new("ShaderNodeMath")
    add.operation = "ADD"
    links.new(height.outputs["Result"], add.inputs[0])
    links.new(bright.outputs["Value"], add.inputs[1])
    background = nodes["Background"]
    background.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(add.outputs["Value"], background.inputs["Strength"])
    bpy.context.scene.world = world


#: The bright patch of the arrays' world: its centre this many degrees above where the array
#: mirrors the camera, fading out over this radius, so the near contacts mirror its dim edge
#: and the far ones its bright middle.
GLOW_ABOVE = 20.0
GLOW_RADIUS = 30.0
#: On the dark look the patch is this much brighter in reflections: a sheen on the silicone and
#: bright metal.
GLOW_MIRRORED = 3.0
#: The arrays' world per look: the patch's height above the mirror direction and its radius
#: (degrees), the world's strength below the horizon and straight up as light and as seen in
#: reflections, the patch's strength and its gain in reflections (:func:`_glow_world`). On the
#: light look reflections see a dark room with a smaller patch 22 deg above the mirror
#: direction: the near contacts mirror the dark, the far ones the patch's edge, so the metal
#: runs from graphite to bright across the array and reads as polished metal on the pale sheet
#: (it was mid-grey before: no contrast).
ARRAY_WORLD = {
    DARK: (GLOW_ABOVE, GLOW_RADIUS, (0.01, 0.12), (0.25, 0.9), 3.0, GLOW_MIRRORED),
    "studio-light": (22.0, 20.0, (0.08, 0.45), (0.05, 0.15), 2.5, 3.0),
}
#: The coils' world: the arrays' dark one, and on the light look reflections as bright as the
#: light (the copper reads as copper, not as a dark mirror).
COIL_WORLD = {
    DARK: ARRAY_WORLD[DARK],
    "studio-light": (GLOW_ABOVE, GLOW_RADIUS, (0.08, 0.45), (0.15, 0.6), 2.0, 1.0),
}


def array_studio(
    look: str, target: Vector, scale: float, camera: Vector, worlds: dict[str, Any] = ARRAY_WORLD
) -> None:
    """The arrays' studio: a soft box above for the shadow, and a world that is dim except for a
    soft bright patch where a flat array, seen from the camera, mirrors it (a little above the
    mirror direction, so the patch's edge runs across the array); the ground only catches the
    shadow."""
    s = scale
    back = (camera - target).normalized()
    mirror = Vector((-back.x, -back.y, back.z))
    # The patch's centre GLOW_ABOVE degrees above the mirror direction, in the vertical plane.
    up = Vector((0.0, 0.0, 1.0))
    side = mirror.cross(up).normalized()
    dark = look == DARK
    above, radius, base, mirrored, strength, gain = worlds[look]
    spot = Matrix.Rotation(math.radians(-above), 3, side) @ mirror
    area_light("key", target, Vector((-0.2 * s, -0.3 * s, 1.4 * s)), (2.0 * s, 1.2 * s), 6.0)
    _glow_world(base, mirrored, spot, strength, math.cos(math.radians(radius)), gain)
    ground = _ground(target, s)
    ground.is_shadow_catcher = True
    # Seen through the sheet the ground would composite as opaque: rays through the silicone
    # go on to the backdrop.
    ground.visible_transmission = False
    shade = (0.07, 0.07, 0.075, 1.0) if dark else (0.25, 0.25, 0.25, 1.0)
    material, _ = _principled("ground", Base_Color=shade, Roughness=0.6)
    ground.data.materials.append(material)


# --- render settings --------------------------------------------------------------------------


def use_device(wanted: str) -> str:
    """``"OPTIX"``, ``"CUDA"`` or ``"CPU"``: the first that works of what ``wanted`` allows."""
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    if wanted != "cpu":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                prefs.compute_device_type = kind
            except TypeError:
                continue
            prefs.refresh_devices()
            devices = [d for d in prefs.devices if d.type == kind]
            if devices:
                for d in prefs.devices:
                    d.use = d.type == kind
                scene.cycles.device = "GPU"
                return kind
        if wanted == "gpu":
            raise RuntimeError("no GPU device for Cycles")
    scene.cycles.device = "CPU"
    return "CPU"


def settings(samples: int, size: list[int], look: str) -> None:
    scene = bpy.context.scene
    scene.cycles.samples = samples
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.01
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    scene.cycles.denoising_prefilter = "ACCURATE"
    if hasattr(scene.cycles, "denoising_use_gpu"):
        scene.cycles.denoising_use_gpu = True
    scene.cycles.max_bounces = 16
    scene.cycles.glossy_bounces = 8
    scene.cycles.transmission_bounces = 8
    scene.cycles.caustics_reflective = False
    scene.cycles.caustics_refractive = False
    scene.cycles.blur_glossy = 0.5
    scene.cycles.sample_clamp_indirect = 10.0
    scene.cycles.seed = 0
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    # Both looks are put on their backdrop afterwards (``render.py``).
    scene.render.film_transparent = True
    scene.render.use_persistent_data = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 30
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Base Contrast"
    scene.view_settings.exposure = 0.0


def place_camera(view: dict[str, Any]) -> Any:
    scene = bpy.context.scene
    data = bpy.data.cameras.new("camera")
    data.lens = view["lens"]
    # Blender's shift is in units of the picture's width; ``view["shift"]`` in half widths.
    data.shift_x, data.shift_y = (v / 2.0 for v in view["shift"])
    data.sensor_fit = "HORIZONTAL"
    data.sensor_width = view["sensor_width"]
    data.clip_start = view["scale"] * 0.01
    data.clip_end = view["scale"] * 100.0
    camera = bpy.data.objects.new("camera", data)
    camera.matrix_world = Matrix(view["camera_matrix"])
    scene.collection.objects.link(camera)
    scene.camera = camera
    return camera


def _fcurves(obj: Any) -> list[Any]:
    """The F-curves of ``obj``'s action (Blender 4.4+ keeps them in slots and layers)."""
    action = obj.animation_data.action
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    slot = obj.animation_data.action_slot
    return [c for layer in action.layers for strip in layer.strips
            for c in strip.channelbag(slot).fcurves]  # fmt: skip


def clear() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def render_view(
    job: dict[str, Any], lead: dict[str, Any], view: dict[str, Any], look: str
) -> tuple[str, list[str]]:
    """Render one view of one lead in one look: the device used and the PNG paths written."""
    clear()
    device = use_device(job["device"])
    settings(view["samples"], view["size"], look)
    family = lead.get("family")
    if family == "grids":
        obj = array_object(
            Path(view["mesh"]), lead["metal"], look, view["radius"], job.get("materials", {})
        )
        # Light through the sheet reaches the backdrop ``render.py`` puts behind it.
        bpy.context.scene.cycles.film_transparent_glass = True
        bpy.context.scene.cycles.film_transparent_roughness = 0.3
    elif family == "coils":
        obj = coil_object(Path(view["mesh"]), look, job.get("materials", {}))
    else:
        obj = lead_object(
            Path(lead["mesh"]), lead["stripes"], look, view["radius"], job.get("materials", {})
        )
    camera = place_camera(view)
    if family in ("grids", "coils"):
        array_studio(
            look, Vector(view["target"]), view["scale"], camera.matrix_world.translation,
            COIL_WORLD if family == "coils" else ARRAY_WORLD,
        )  # fmt: skip
    else:
        STUDIOS[look](Vector(view["target"]), view["scale"], camera.matrix_world.translation)
    out = Path(job["out"]) / lead["id"] / look
    out.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    obj.matrix_world = Matrix(view["lead_matrix"])
    if view["kind"] != "turntable":
        path = out / f"{view['name']}_alpha.png"
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        written = [str(path)]
    else:
        # The lead (array) turns about its own axis (its x axis): world x at the axis height,
        # through a parent.
        pivot = bpy.data.objects.new("pivot", None)
        scene.collection.objects.link(pivot)
        height = view["axis_height"]
        pivot.location = (0.0, 0.0, height)
        obj.parent = pivot
        # Set from the known location: pivot.matrix_world is stale until the next update.
        obj.matrix_parent_inverse = Matrix.Translation((0.0, 0.0, -height))
        frames = view["frames"]
        for frame, angle in ((1, 0.0), (frames + 1, -2.0 * math.pi)):
            pivot.rotation_euler.x = angle
            pivot.keyframe_insert("rotation_euler", index=0, frame=frame)
        for curve in _fcurves(pivot):
            for key in curve.keyframe_points:
                key.interpolation = "LINEAR"
        scene.frame_start, scene.frame_end = 1, frames
        frames_dir = out / f"{view['name']}_frames"
        scene.render.filepath = str(frames_dir / "####")
        bpy.ops.render.render(animation=True)
        written = [str(frames_dir / f"{f:04d}.png") for f in range(1, frames + 1)]
    print(f"neurodevices-render: {lead['id']} {view['name']} {look} on {device}", flush=True)
    return device, written


def main(argv: list[str]) -> int:
    job_path = Path(argv[argv.index("--") + 1])
    job = json.loads(job_path.read_text(encoding="utf-8"))
    report: dict[str, Any] = {"blender": bpy.app.version_string, "views": []}
    entries = [("lead", e) for e in job.get("leads", [])]
    entries += [("array", e) for e in job.get("arrays", [])]
    entries += [("coil", e) for e in job.get("coils", [])]
    for key, lead in entries:
        for view in lead["views"]:
            for look in view["looks"]:
                start = time.monotonic()
                device, paths = render_view(job, lead, view, look)
                report["views"].append(
                    {
                        key: lead["id"],
                        "view": view["name"],
                        "look": look,
                        "seconds": round(time.monotonic() - start, 2),
                        "files": paths,
                        "device": device,
                    }
                )
    Path(job["report"]).write_text(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
