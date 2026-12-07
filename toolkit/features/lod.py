"""Başlık: LOD

Seçili her mesh için:
    <Ad>            (Empty, eski konumda)
      ├ <Ad>_LOD0   (orijinal)
      ├ <Ad>_LOD1   (Decimate)
      └ <Ad>_LOD2 ...
Bu yapı tek FBX olarak export edilince Unity otomatik LOD Group kurar
(Export panelinde "Child'ları Dahil Et" açık, Empty'yi seçip export et).
"""

import re

import bpy
from mathutils import Matrix

from ..core import SubPanel

LOD_RE = re.compile(r"_LOD\d+$")
DECIMATE = "TK LOD Decimate"


class ToolkitLodSettings(bpy.types.PropertyGroup):
    count: bpy.props.IntProperty(name="LOD Sayısı", default=3, min=1, max=6,
                                 description="LOD0 hariç kaç seviye üretilecek")
    factor: bpy.props.FloatProperty(name="Oran Çarpanı", default=0.5, min=0.05, max=0.95,
                                    subtype="FACTOR",
                                    description="Her seviye bir öncekinin bu oranı kadar üçgen")
    apply: bpy.props.BoolProperty(name="Decimate'i Uygula", default=False,
                                  description="Kapalı: Decimate modifier olarak kalır, sonra ayarlayabilirsin")
    hide: bpy.props.BoolProperty(name="LOD1+ Gizle", default=True,
                                 description="Viewport'ta sadece LOD0 görünsün (export'a yine dahil olur)")


def _tris(me):
    return len(me.loops) - 2 * len(me.polygons)


class TOOLKIT_OT_generate_lods(bpy.types.Operator):
    """Seçili mesh'lerden LOD seviyeleri üretir (Empty altında _LOD0, _LOD1...)"""

    bl_idname = "toolkit.generate_lods"
    bl_label = "LOD Üret"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and any(o.type == "MESH" for o in context.selected_objects)

    def execute(self, context):
        s = context.scene.toolkit_lod
        made, skipped = 0, 0
        new_roots = []
        for ob in [o for o in context.selected_objects if o.type == "MESH" and not o.library]:
            if LOD_RE.search(ob.name):
                skipped += 1
                continue
            base = ob.name
            mw = ob.matrix_world.copy()
            cols = list(ob.users_collection)

            ob.name = f"{base}_LOD0"
            root = bpy.data.objects.new(base, None)
            root.empty_display_type = "PLAIN_AXES"
            root.empty_display_size = max(ob.dimensions) * 0.25 or 0.25
            for c in cols:
                c.objects.link(root)
            root.parent = ob.parent
            root.matrix_world = Matrix.Translation(mw.translation)  # sadece konum
            ob.parent = root
            ob.matrix_world = mw

            ratio = 1.0
            for i in range(1, s.count + 1):
                ratio *= s.factor
                lod = ob.copy()
                lod.data = ob.data.copy()
                lod.name = f"{base}_LOD{i}"
                lod.data.name = lod.name
                for c in cols:
                    c.objects.link(lod)
                lod.parent = root
                lod.matrix_world = mw
                dec = lod.modifiers.new(DECIMATE, "DECIMATE")
                dec.ratio = ratio
                if s.apply:
                    context.view_layer.update()
                    dg = context.evaluated_depsgraph_get()
                    new_me = bpy.data.meshes.new_from_object(lod.evaluated_get(dg))
                    old = lod.data
                    lod.modifiers.clear()
                    lod.data = new_me
                    new_me.name = lod.name
                    if old.users == 0:
                        bpy.data.meshes.remove(old)
                if s.hide:
                    lod.hide_set(True)
                made += 1
            ob.data.name = ob.name
            new_roots.append(root)

        for o in context.selected_objects:
            o.select_set(False)
        for r in new_roots:
            r.select_set(True)
        if new_roots:
            context.view_layer.objects.active = new_roots[0]

        msg = f"{len(new_roots)} obje için {made} LOD üretildi"
        if skipped:
            msg += f" ({skipped} zaten _LOD adlı obje atlandı)"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


def _lod_group(ob):
    """Seçili obje bir LOD grubunun parçasıysa (root Empty veya _LODn) root'u döndürür."""
    if ob.type == "EMPTY" and any(LOD_RE.search(c.name) for c in ob.children):
        return ob
    if LOD_RE.search(ob.name) and ob.parent:
        return ob.parent
    return None


class TOOLKIT_OT_show_lod(bpy.types.Operator):
    """Seçili LOD gruplarında sadece bu seviyeyi göster"""

    bl_idname = "toolkit.show_lod"
    bl_label = "LOD Göster"
    bl_options = {"REGISTER", "UNDO"}

    level: bpy.props.IntProperty(default=0)

    def execute(self, context):
        roots = {r for r in map(_lod_group, context.selected_objects) if r}
        for r in roots:
            for c in r.children:
                m = LOD_RE.search(c.name)
                if m:
                    c.hide_set(int(m.group()[4:]) != self.level)
        return {"FINISHED"}


class TOOLKIT_PT_lod(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_lod"
    bl_label = "LOD"
    bl_icon_name = "MOD_DECIM"

    def draw(self, context):
        layout = self.layout
        s = context.scene.toolkit_lod
        col = layout.column(align=True)
        col.prop(s, "count")
        col.prop(s, "factor", slider=True)

        tris = sum(_tris(o.data) for o in context.selected_objects
                   if o.type == "MESH" and not LOD_RE.search(o.name))
        box = layout.box()
        col = box.column(align=True)
        ratio = 1.0
        for i in range(s.count + 1):
            est = f"  (~{int(tris * ratio):,} tris)" if tris else ""
            col.label(text=f"LOD{i}: %{ratio * 100:.0f}{est}")
            ratio *= s.factor

        row = layout.row(align=True)
        row.prop(s, "apply", toggle=True)
        row.prop(s, "hide", toggle=True)
        layout.operator(TOOLKIT_OT_generate_lods.bl_idname, icon="MOD_DECIM")

        roots = {r for r in map(_lod_group, context.selected_objects) if r}
        if roots:
            levels = max(int(LOD_RE.search(c.name).group()[4:])
                         for r in roots for c in r.children if LOD_RE.search(c.name))
            layout.label(text="Önizleme:")
            row = layout.row(align=True)
            for i in range(levels + 1):
                row.operator(TOOLKIT_OT_show_lod.bl_idname, text=f"LOD{i}").level = i


classes = (
    ToolkitLodSettings,
    TOOLKIT_OT_generate_lods,
    TOOLKIT_OT_show_lod,
    TOOLKIT_PT_lod,
)


def register_extra():
    bpy.types.Scene.toolkit_lod = bpy.props.PointerProperty(type=ToolkitLodSettings)


def unregister_extra():
    del bpy.types.Scene.toolkit_lod
