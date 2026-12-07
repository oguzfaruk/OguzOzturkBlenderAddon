"""Başlık: Texel Density

Texel density = dokunun 1 metreye düşen piksel sayısı (px/m).
Objeler arasında tutarlı olmazsa bazı modeller bulanık, bazıları keskin görünür.
"""

import math

import bpy
import numpy as np

from ..core import SubPanel, selected_meshes

SIZES = ("256", "512", "1024", "2048", "4096", "8192")


class ToolkitTexelItem(bpy.types.PropertyGroup):
    obj: bpy.props.StringProperty()
    density: bpy.props.FloatProperty()  # px/m, -1 = UV yok


class ToolkitTexelSettings(bpy.types.PropertyGroup):
    tex_size: bpy.props.EnumProperty(name="Doku", items=[(s, f"{s} px", "") for s in SIZES],
                                     default="2048")
    target: bpy.props.FloatProperty(name="Hedef (px/m)", default=1024.0, min=1.0, soft_max=8192.0,
                                    precision=0)
    tolerance: bpy.props.FloatProperty(name="Tolerans", default=0.2, min=0.01, max=1.0,
                                       subtype="FACTOR", description="Hedeften bu oranda sapma sorun sayılır")


def uv_and_world_area(ob):
    """(UV alanı, dünya alanı) — aktif UV map üzerinden, obje transformu dahil."""
    me = ob.data
    uv = me.uv_layers.active
    if uv is None or not me.polygons:
        return None
    me.calc_loop_triangles()
    n = len(me.loop_triangles)
    if n == 0:
        return None
    tri_v = np.empty(n * 3, dtype=np.int32)
    tri_l = np.empty(n * 3, dtype=np.int32)
    me.loop_triangles.foreach_get("vertices", tri_v)
    me.loop_triangles.foreach_get("loops", tri_l)

    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    m = np.array(ob.matrix_world)
    co = co @ m[:3, :3].T + m[:3, 3]

    uvs = np.empty(len(me.loops) * 2, dtype=np.float64)
    uv.data.foreach_get("uv", uvs)
    uvs = uvs.reshape(-1, 2)

    p = co[tri_v].reshape(n, 3, 3)
    world = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1).sum()
    q = uvs[tri_l].reshape(n, 3, 2)
    a, b = q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]
    uv_area = 0.5 * np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum()
    return float(uv_area), float(world)


def texel_density(ob, tex_size):
    areas = uv_and_world_area(ob)
    if areas is None or areas[1] <= 0:
        return None
    return math.sqrt(areas[0] / areas[1]) * tex_size


class TOOLKIT_OT_texel_measure(bpy.types.Operator):
    """Seçili mesh'lerin texel density değerini ölçer"""

    bl_idname = "toolkit.texel_measure"
    bl_label = "Ölç"

    @classmethod
    def poll(cls, context):
        return bool(selected_meshes(context))

    def execute(self, context):
        s = context.scene.toolkit_texel
        items = context.scene.toolkit_texel_items
        items.clear()
        size = int(s.tex_size)
        for ob in sorted(selected_meshes(context), key=lambda o: o.name):
            d = texel_density(ob, size)
            it = items.add()
            it.obj = ob.name
            it.density = -1.0 if d is None else d
        return {"FINISHED"}


class TOOLKIT_OT_texel_set(bpy.types.Operator):
    """Seçili mesh'lerin UV'lerini hedef texel density'ye ölçekler (UV merkezi etrafında).
    Atlas/trim sheet kullanıyorsan UV'ler 0-1 dışına taşabilir"""

    bl_idname = "toolkit.texel_set"
    bl_label = "Hedefe Ölçekle"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(selected_meshes(context))

    def execute(self, context):
        s = context.scene.toolkit_texel
        size = int(s.tex_size)
        done, seen = 0, set()
        for ob in selected_meshes(context):
            me = ob.data
            if me.as_pointer() in seen or me.library:
                continue
            d = texel_density(ob, size)
            if not d:
                continue
            seen.add(me.as_pointer())
            k = s.target / d
            uv = me.uv_layers.active
            uvs = np.empty(len(me.loops) * 2, dtype=np.float64)
            uv.data.foreach_get("uv", uvs)
            uvs = uvs.reshape(-1, 2)
            c = (uvs.min(axis=0) + uvs.max(axis=0)) / 2
            uvs = (uvs - c) * k + c
            uv.data.foreach_set("uv", uvs.ravel())
            me.update()
            done += 1
        bpy.ops.toolkit.texel_measure()
        self.report({"INFO"}, f"{done} mesh {s.target:.0f} px/m'ye ölçeklendi")
        return {"FINISHED"}


class TOOLKIT_OT_texel_select(bpy.types.Operator):
    """Bu objeyi seç"""

    bl_idname = "toolkit.texel_select"
    bl_label = "Seç"

    obj: bpy.props.StringProperty()

    def execute(self, context):
        o = context.view_layer.objects.get(self.obj)
        if o is None:
            return {"CANCELLED"}
        for x in context.selected_objects:
            x.select_set(False)
        o.select_set(True)
        context.view_layer.objects.active = o
        return {"FINISHED"}


class TOOLKIT_PT_texel(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_texel"
    bl_label = "Texel Density"
    bl_icon_name = "TEXTURE"

    def draw(self, context):
        layout = self.layout
        s = context.scene.toolkit_texel
        col = layout.column(align=True)
        col.prop(s, "tex_size")
        col.prop(s, "target")
        col.prop(s, "tolerance", slider=True)
        row = layout.row(align=True)
        row.operator(TOOLKIT_OT_texel_measure.bl_idname, icon="DRIVER_DISTANCE")
        row.operator(TOOLKIT_OT_texel_set.bl_idname, icon="FULLSCREEN_ENTER")

        items = context.scene.toolkit_texel_items
        if not items:
            return
        col = layout.column(align=True)
        for it in items:
            row = col.row(align=True)
            if it.density < 0:
                row.label(text=f"{it.obj}: UV yok", icon="ERROR")
            else:
                off = abs(it.density - s.target) / s.target > s.tolerance
                row.alert = off
                row.label(text=f"{it.obj}: {it.density:.0f} px/m",
                          icon="ERROR" if off else "CHECKMARK")
            row.operator(TOOLKIT_OT_texel_select.bl_idname, text="", icon="RESTRICT_SELECT_OFF"
                         ).obj = it.obj


classes = (
    ToolkitTexelItem,
    ToolkitTexelSettings,
    TOOLKIT_OT_texel_measure,
    TOOLKIT_OT_texel_set,
    TOOLKIT_OT_texel_select,
    TOOLKIT_PT_texel,
)


def register_extra():
    bpy.types.Scene.toolkit_texel = bpy.props.PointerProperty(type=ToolkitTexelSettings)
    bpy.types.Scene.toolkit_texel_items = bpy.props.CollectionProperty(type=ToolkitTexelItem)


def unregister_extra():
    del bpy.types.Scene.toolkit_texel
    del bpy.types.Scene.toolkit_texel_items
