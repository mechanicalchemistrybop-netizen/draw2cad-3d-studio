"""
cad_exporter.py — Universal Parametric CAD Exporter (v2.1)
Converts ANY Draw2CAD 3D v2 Universal JSON model (hollow, solid, flanged,
asymmetrical, multi-part) into:
  1. FreeCAD Python / OpenCASCADE B-Rep script (.py -> exports .STEP & .STL)
  2. FluidCAD JavaScript parametric code (.part.js)
"""

import json


def _safe_filename(raw: str, fallback: str = "model_v2") -> str:
    cleaned = "".join(c if c.isalnum() or c in "_-" else "_" for c in str(raw or ""))
    return cleaned.strip("_-") or fallback


def _safe_comment(text: str) -> str:
    return str(text or "").replace("\\", "\\\\").replace('"""', "'''").replace("\r", " ").replace("\n", " ").strip()


def generate_freecad_script(model: dict) -> str:
    meta = model.get("meta") or {}
    title = _safe_comment(meta.get("title", "Universal CAD Model"))
    dwg_no = _safe_comment(meta.get("drawingNo", "DWG-V2"))
    try:
        density = float(meta.get("density", 7.85))
    except (TypeError, ValueError):
        density = 7.85
    safe_name = _safe_filename(dwg_no)
    payload_repr = repr(json.dumps(model, indent=2, ensure_ascii=False))

    return f'''"""
FreeCAD Universal OpenCASCADE B-Rep Generator — Draw2CAD 3D Studio v2.1
Title:      {title}
Drawing No: {dwg_no}
Supports:   revolve, extrude (with holes), box, cylinder, keyed_bore, flange_pcd

Run headlessly:  freecadcmd {safe_name}_freecad.py
Exports:         {safe_name}.step  and  {safe_name}.stl
"""

import json
import math
import FreeCAD as App
import Part
import Mesh

MODEL = json.loads({payload_repr})


def apply_transform(shape, part):
    rot = part.get("rot") or [0, 0, 0]  # degrees [rx, ry, rz]
    pos = part.get("pos") or [0, 0, 0]  # mm [x, y, z]
    if len(rot) >= 3:
        if rot[0]:
            shape.rotate(App.Vector(0, 0, 0), App.Vector(1, 0, 0), float(rot[0]))
        if rot[1]:
            shape.rotate(App.Vector(0, 0, 0), App.Vector(0, 1, 0), float(rot[1]))
        if rot[2]:
            shape.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), float(rot[2]))
    if len(pos) >= 3:
        shape.translate(App.Vector(float(pos[0]), float(pos[1]), float(pos[2])))
    return shape


def build_part_shape(p):
    t = p.get("type", "box")

    if t == "box":
        w = max(0.1, float(p.get("w", 50)))
        h = max(0.1, float(p.get("h", 50)))
        d = max(0.1, float(p.get("d", 50)))
        return Part.makeBox(w, h, d, App.Vector(-w / 2.0, -h / 2.0, -d / 2.0))

    if t == "cylinder":
        L = max(0.1, float(p.get("len", 100)))
        ro = max(0.1, float(p.get("od", 50)) / 2.0)
        ri = max(0.0, float(p.get("id", 0)) / 2.0)
        axis = App.Vector(1, 0, 0)
        outer = Part.makeCylinder(ro, L, App.Vector(0, 0, 0), axis)
        if 0.05 < ri < ro:
            inner = Part.makeCylinder(ri, L + 2.0, App.Vector(-1, 0, 0), axis)
            return outer.cut(inner)
        return outer

    if t == "revolve":
        # profile: list of [x_mm, r_mm] revolved around X axis
        raw_pts = p.get("profile") or []
        pts = []
        for pt in raw_pts:
            v = App.Vector(float(pt[0]), 0.0, max(0.0, float(pt[1])))
            if not pts or pts[-1].distanceToPoint(v) > 1e-4:
                pts.append(v)
        if len(pts) < 3:
            return None
        if pts[0].distanceToPoint(pts[-1]) > 1e-4:
            pts.append(pts[0])
        wire = Part.makePolygon(pts)
        face = Part.Face(wire)
        return face.revolve(App.Vector(0, 0, 0), App.Vector(1, 0, 0), 360)

    if t == "extrude":
        # contour: [[x,y], ...], holes: [{{x,y,r}}, ...], depth along +Z
        contour = p.get("contour") or []
        depth = max(0.1, float(p.get("depth", 20)))
        pts = []
        for c in contour:
            v = App.Vector(float(c[0]), float(c[1]), 0.0)
            if not pts or pts[-1].distanceToPoint(v) > 1e-4:
                pts.append(v)
        if len(pts) < 3:
            return None
        if pts[0].distanceToPoint(pts[-1]) > 1e-4:
            pts.append(pts[0])
        face = Part.Face(Part.makePolygon(pts))
        solid = face.extrude(App.Vector(0, 0, depth))
        for h in p.get("holes") or []:
            hx = float(h.get("x", 0))
            hy = float(h.get("y", 0))
            hr = max(0.1, float(h.get("r", 5)))
            hole_cyl = Part.makeCylinder(hr, depth + 4.0, App.Vector(hx, hy, -2.0), App.Vector(0, 0, 1))
            solid = solid.cut(hole_cyl)
        return solid

    if t == "flange_pcd":
        # Hollow flanged disc along X with PCD thru holes + optional extra holes
        L = max(0.1, float(p.get("len", 33)))
        ro = max(0.5, float(p.get("od", 200)) / 2.0)
        ri = max(0.0, float(p.get("id", 0)) / 2.0)
        solid = Part.makeCylinder(ro, L, App.Vector(0, 0, 0), App.Vector(1, 0, 0))
        if 0.05 < ri < ro:
            solid = solid.cut(Part.makeCylinder(ri, L + 4.0, App.Vector(-2, 0, 0), App.Vector(1, 0, 0)))
        pcd_r = float(p.get("pcd", 160)) / 2.0
        count = max(0, int(p.get("holeCount", 8)))
        hr = max(0.1, float(p.get("holeDia", 14)) / 2.0)
        start_deg = float(p.get("startAngle", 0))
        for i in range(count):
            a = math.radians(start_deg + i * (360.0 / max(1, count)))
            cyl = Part.makeCylinder(
                hr,
                L + 4.0,
                App.Vector(-2, pcd_r * math.cos(a), pcd_r * math.sin(a)),
                App.Vector(1, 0, 0),
            )
            solid = solid.cut(cyl)
        for deg in p.get("extraAngles") or []:
            a = math.radians(float(deg))
            ehr = max(0.1, float(p.get("extraHoleDia", p.get("holeDia", 12))) / 2.0)
            cyl = Part.makeCylinder(
                ehr,
                L + 4.0,
                App.Vector(-2, pcd_r * math.cos(a), pcd_r * math.sin(a)),
                App.Vector(1, 0, 0),
            )
            solid = solid.cut(cyl)
        return solid

    if t == "keyed_bore":
        # Solid/hollow cylinder along X with internal (bore) or external (shaft) keyway
        L = max(0.1, float(p.get("len", 200)))
        ro = max(0.5, float(p.get("od", 150)) / 2.0)
        ri = max(0.0, float(p.get("id", 0)) / 2.0)
        kw_w = max(0.0, float(p.get("kwWidth", 20)))
        kw_d = max(0.0, float(p.get("kwDepth", 8)))
        is_int = bool(p.get("isInternal", ri > 0.05))
        solid = Part.makeCylinder(ro, L, App.Vector(0, 0, 0), App.Vector(1, 0, 0))
        if 0.05 < ri < ro:
            solid = solid.cut(Part.makeCylinder(ri, L + 4.0, App.Vector(-2, 0, 0), App.Vector(1, 0, 0)))
        if kw_w > 0 and kw_d > 0:
            if is_int and ri > 0.05:
                box = Part.makeBox(L + 4.0, kw_w, kw_d + 4.0, App.Vector(-2, -kw_w / 2.0, ri - 4.0))
            else:
                box = Part.makeBox(L + 4.0, kw_w, kw_d + 4.0, App.Vector(-2, -kw_w / 2.0, ro - kw_d))
            solid = solid.cut(box)
        return solid

    return None


def main():
    doc = App.newDocument("{safe_name}")
    objs = []
    total_vol = 0.0

    for i, p in enumerate(MODEL.get("parts") or [], 1):
        shape = build_part_shape(p)
        if shape is None:
            continue
        shape = apply_transform(shape, p)
        name = "".join(c if c.isalnum() or c == "_" else "_" for c in str(p.get("name", f"Part_{{i}}")))
        obj = doc.addObject("Part::Feature", f"P{{i}}_{{name}}")
        obj.Shape = shape
        total_vol += shape.Volume
        objs.append(obj)

    doc.recompute()
    if objs:
        Part.export(objs, "{safe_name}.step")
        Mesh.export(objs, "{safe_name}.stl")
    mass = (total_vol / 1e6) * {density}
    print(f"Built {{len(objs)}} parts | Est. mass: {{mass:.2f}} kg | Exported {safe_name}.step & .stl")


if __name__ == "__main__":
    main()
'''


def generate_fluidcad_script(model: dict) -> str:
    meta = model.get("meta") or {}
    title = _safe_comment(meta.get("title", "Universal CAD Model"))
    dwg_no = _safe_comment(meta.get("drawingNo", "DWG-V2"))
    try:
        density = float(meta.get("density", 7.85))
    except (TypeError, ValueError):
        density = 7.85
    parts_json = json.dumps(model.get("parts") or [], indent=2, ensure_ascii=False)

    return f"""// FluidCAD Universal Parametric Model — Draw2CAD 3D Studio v2.1
// Title:      {title}
// Drawing No: {dwg_no}
// Density:    {density} g/cm³ | Units: mm

export const MODEL_META = {{
  title: {json.dumps(title)},
  drawingNo: {json.dumps(dwg_no)},
  density: {density},
  units: 'mm',
}};

export const PARTS_SPEC = {parts_json};

/**
 * Helper to translate/rotate each parametric feature specification
 * into FluidCAD / OpenCASCADE-compatible operations.
 */
export function buildAssemblySpec(parts = PARTS_SPEC) {{
  return parts.map((p, index) => ({{
    id: `part_${{index + 1}}`,
    name: p.name || `Part ${{index + 1}}`,
    type: p.type || 'box',
    transform: {{
      position: p.pos || [0, 0, 0],
      rotationDeg: p.rot || [0, 0, 0],
      explodeOffset: p.explode || [0, 0, 0],
    }},
    appearance: {{ color: p.color || '#b8c6d6' }},
    parameters: {{ ...p }},
  }}));
}}

export const assemblyPlan = buildAssemblySpec();
export default {{ meta: MODEL_META, parts: assemblyPlan }};
"""
