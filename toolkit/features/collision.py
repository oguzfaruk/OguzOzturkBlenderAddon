"""Başlık: Collision

Collision mesh'leri objenin child'ı olarak oluşturulur; Export panelinde
"Child'ları Dahil Et" açıkken aynı FBX'e girerler.

Unreal adlandırması (FBX import'ta otomatik tanınır):
    UBX_<Ad>_01  kutu     USP_<Ad>_01  küre     UCX_<Ad>_01  convex
Unity adlandırması: <Ad>_Collider_01 (Unity'de Mesh Collider / Convex olarak bağlanır)
"""

import re

import bmesh
import bpy
from mathutils import Vector

from ..core import SubPanel

PREFIX = {"BOX": "UBX_", "SPHERE": "USP_", "CONVEX": "UCX_"}
COLLISION_RE = re.compile(r"^(UBX|USP|UCX|UCP)_|_Collider_\d+$")


class ToolkitCollisionSettings(bpy.types.PropertyGroup):
    naming: bpy.props.EnumProperty(name="Adlandırma", items=(
        ("UNREAL", "Unreal", "UBX_ / USP_ / UCX_ ön ekleri"),
        ("UNITY", "Unity", "<Ad>_Collider_01"),
    ))
    shape: bpy.props.EnumProperty(name="Şekil", items=(
        ("BOX", "Kutu", "Hizalı bounding box", "MESH_CUBE", 0),
        ("SPHERE", "Küre", "Kuşatan küre", "MESH_UVSPHERE", 1),
        ("CONVEX", "Convex", "Convex hull", "MESH_ICOSPHERE", 2),
    ), default="CONVEX")
    max_verts: bpy.props.IntProperty(
        name="Max Vertex", default=32, min=0, max=255,
        description="Convex hull vertex sınırı (0 = sınırsız). Unity convex için 255 üçgen sınırı var")


def collision_name(base, s, existing):
    for i in range(1, 100):
        n = (f"{PREFIX[s.shape]}{base}_{i:02d}" if s.naming == "UNREAL"
             else f"{base}_Collider_{i:02d}")
        if n not in existing:
            return n
    return f"{base}_Collision"


def _box(bm, pts):
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    size = hi - lo
    for i, s in enumerate(size):  # düz objede sıfır kalınlık olmasın
        if s < 1e-4:
            lo[i] -= 0.005
            hi[i] += 0.005
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector(lo[i] + (v.co[i] + 0.5) * (hi[i] - lo[i]) for i in range(3))


def _sphere(bm, pts):
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    c = (lo + hi) / 2
    r = max((p - c).length for p in pts) or 0.01
    bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=r)
    bmesh.ops.translate(bm, verts=bm.verts, vec=c)


def _hull(bm, pts):
    vs = [bm.verts.new(p) for p in pts]
    res = bmesh.ops.convex_hull(bm, input=vs)
    junk = set(res["geom_interior"]) | set(res["geom_unused"])
    bmesh.ops.delete(bm, geom=[g for g in junk if isinstance(g, bmesh.types.BMVert)], context="VERTS")


def convex_mesh(pts, max_verts, name):
    """Convex hull; vertex sınırını aşarsa Decimate ile azaltıp yeniden hull alır."""
    bm = bmesh.new()
    _hull(bm, pts)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    tries = 0
    while max_verts and len(me.vertices) > max_verts and tries < 8:
        tmp = bpy.data.objects.new("__tk_tmp", me)
        bpy.context.scene.collection.objects.link(tmp)
        dec = tmp.modifiers.new("d", "DECIMATE")
        dec.ratio = max(0.02, max_verts / len(me.vertices) * 0.9)
        dg = bpy.context.evaluated_depsgraph_get()
        reduced = [v.co.copy() for v in tmp.evaluated_get(dg).to_mesh().vertices]
        tmp.evaluated_get(dg).to_mesh_clear()
        bpy.data.objects.remove(tmp)
        bm = bmesh.new()
        _hull(bm, reduced)
        bm.to_mesh(me)
        bm.free()
        tries += 1
    return me


def source_points(context, ob):
    """Edit Mode'da seçili vertex'ler, değilse modifier'lar dahil tüm vertex'ler (obje local)."""
    if ob.mode == "EDIT":
        bm = bmesh.from_edit_mesh(ob.data)
        return [v.co.copy() for v in bm.verts if v.select and not v.hide]
    dg = context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    pts = [v.co.copy() for v in me.vertices]
    ev.to_mesh_clear()
    return pts


class TOOLKIT_OT_make_collision(bpy.types.Operator):
    """Seçili objeler için collision mesh oluşturur (Edit Mode'da: seçili vertex'lerden)"""

    bl_idname = "toolkit.make_collision"
    bl_label = "Collision Oluştur"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"} and any(
            o.type == "MESH" for o in context.selected_objects)

    def execute(self, context):
        s = context.scene.toolkit_collision
        if context.mode == "EDIT_MESH":
            targets = [o for o in context.objects_in_mode_unique_data]
        else:
            targets = [o for o in context.selected_objects
                       if o.type == "MESH" and not COLLISION_RE.search(o.name)]
        existing = set(bpy.data.objects.keys())
        made = []
        for ob in targets:
            pts = source_points(context, ob)
            if len(pts) < (1 if s.shape != "CONVEX" else 4):
                continue
            name = collision_name(ob.name, s, existing)
            existing.add(name)
            if s.shape == "CONVEX":
                me = convex_mesh(pts, s.max_verts, name)
            else:
                bm = bmesh.new()
                (_box if s.shape == "BOX" else _sphere)(bm, pts)
                me = bpy.data.meshes.new(name)
                bm.to_mesh(me)
                bm.free()
            col = bpy.data.objects.new(name, me)
            for c in ob.users_collection:
                c.objects.link(col)
            col.parent = ob                 # obje local uzayında, onunla hareket eder
            col.display_type = "WIRE"
            col.hide_render = True
            made.append(col)

        if not made:
            self.report({"WARNING"}, "Collision oluşturulamadı (convex için en az 4 vertex gerekir)")
            return {"CANCELLED"}
        self.report({"INFO"}, f"{len(made)} collision oluşturuldu: " + ", ".join(o.name for o in made[:3])
                    + ("…" if len(made) > 3 else ""))
        return {"FINISHED"}


class TOOLKIT_OT_remove_collision(bpy.types.Operator):
    """Seçili objelerin child'ı olan collision mesh'lerini siler"""

    bl_idname = "toolkit.remove_collision"
    bl_label = "Collision'ları Sil"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(context.selected_objects)

    def execute(self, context):
        victims = {c for o in context.selected_objects for c in o.children
                   if COLLISION_RE.search(c.name)}
        victims |= {o for o in context.selected_objects if COLLISION_RE.search(o.name)}
        n = len(victims)
        for o in victims:
            me = o.data
            bpy.data.objects.remove(o)
            if me and me.users == 0:
                bpy.data.meshes.remove(me)
        self.report({"INFO"}, f"{n} collision silindi")
        return {"FINISHED"}


class TOOLKIT_PT_collision(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_collision"
    bl_label = "Collision"
    bl_icon_name = "MOD_PHYSICS"

    def draw(self, context):
        layout = self.layout
        s = context.scene.toolkit_collision
        layout.row().prop(s, "naming", expand=True)
        layout.row().prop(s, "shape", expand=True)
        if s.shape == "CONVEX":
            layout.prop(s, "max_verts")
        col = layout.column(align=True)
        col.scale_y = 1.2
        col.operator(TOOLKIT_OT_make_collision.bl_idname,
                     text="Seçimden Collision" if context.mode == "EDIT_MESH" else "Collision Oluştur",
                     icon="MOD_PHYSICS")
        layout.operator(TOOLKIT_OT_remove_collision.bl_idname, icon="TRASH")
        if context.mode == "EDIT_MESH":
            layout.label(text="Seçili vertex'lerden parça parça collision", icon="INFO")


classes = (
    ToolkitCollisionSettings,
    TOOLKIT_OT_make_collision,
    TOOLKIT_OT_remove_collision,
    TOOLKIT_PT_collision,
)


def register_extra():
    bpy.types.Scene.toolkit_collision = bpy.props.PointerProperty(type=ToolkitCollisionSettings)


def unregister_extra():
    del bpy.types.Scene.toolkit_collision
