"""Başlık: Mesh Temizlik"""

import bmesh
import bpy

from ..core import SubPanel, selected_meshes, unique_meshes


class _MeshOp:
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(selected_meshes(context))


class TOOLKIT_OT_clear_split_normals(_MeshOp, bpy.types.Operator):
    """Seçili tüm mesh'lerin Custom Split Normals verisini temizler"""

    bl_idname = "toolkit.clear_split_normals"
    bl_label = "Clear Custom Split Normals"

    def execute(self, context):
        cleared = 0
        for ob in selected_meshes(context):
            me = ob.data
            if me.library or not me.has_custom_normals:
                continue
            with context.temp_override(
                object=ob, active_object=ob, selected_objects=[ob], selected_editable_objects=[ob]
            ):
                bpy.ops.mesh.customdata_custom_splitnormals_clear()
            if not me.has_custom_normals:
                cleared += 1

        self.report({"INFO"}, f"{cleared} mesh'ten custom normals temizlendi")
        return {"FINISHED"}


class TOOLKIT_OT_merge_by_distance(_MeshOp, bpy.types.Operator):
    """Seçili tüm mesh'lerde üst üste binen vertex'leri birleştirir"""

    bl_idname = "toolkit.merge_by_distance"
    bl_label = "Merge by Distance"

    distance: bpy.props.FloatProperty(name="Mesafe", default=0.0001, min=0.0,
                                      subtype="DISTANCE", precision=5)

    def execute(self, context):
        removed = 0
        for me in unique_meshes(context.selected_objects):
            bm = bmesh.new()
            bm.from_mesh(me)
            before = len(bm.verts)
            bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=self.distance)
            diff = before - len(bm.verts)
            if diff:
                bm.to_mesh(me)
                me.update()
                removed += diff
            bm.free()
        self.report({"INFO"}, f"{removed} vertex birleştirildi")
        return {"FINISHED"}


class TOOLKIT_OT_delete_loose(_MeshOp, bpy.types.Operator):
    """Seçili tüm mesh'lerde hiçbir yüze bağlı olmayan kenar ve vertex'leri siler"""

    bl_idname = "toolkit.delete_loose"
    bl_label = "Delete Loose"

    def execute(self, context):
        rv = re = 0
        for me in unique_meshes(context.selected_objects):
            bm = bmesh.new()
            bm.from_mesh(me)
            v0, e0 = len(bm.verts), len(bm.edges)
            loose_edges = [e for e in bm.edges if not e.link_faces]
            if loose_edges:
                bmesh.ops.delete(bm, geom=loose_edges, context="EDGES")
            loose_verts = [v for v in bm.verts if not v.link_edges]
            if loose_verts:
                bmesh.ops.delete(bm, geom=loose_verts, context="VERTS")
            if len(bm.verts) != v0 or len(bm.edges) != e0:
                rv += v0 - len(bm.verts)
                re += e0 - len(bm.edges)
                bm.to_mesh(me)
                me.update()
            bm.free()
        self.report({"INFO"}, f"{rv} vertex, {re} kenar silindi")
        return {"FINISHED"}


class TOOLKIT_OT_clean_uv_maps(_MeshOp, bpy.types.Operator):
    """Render için aktif olan UV map'i tutar, diğerlerini siler ve adını 'UVMap' yapar"""

    bl_idname = "toolkit.clean_uv_maps"
    bl_label = "Tek UV Map Bırak"

    def execute(self, context):
        removed = renamed = no_uv = 0
        for me in unique_meshes(context.selected_objects):
            uvs = me.uv_layers
            if not uvs:
                no_uv += 1
                continue
            keep = next((u.name for u in uvs if u.active_render), uvs[0].name)
            for name in [u.name for u in uvs if u.name != keep]:
                uvs.remove(uvs[name])
                removed += 1
            if uvs[0].name != "UVMap":
                uvs[0].name = "UVMap"
                renamed += 1
            uvs.active = uvs[0]
            uvs[0].active_render = True
        msg = f"{removed} UV map silindi, {renamed} yeniden adlandırıldı"
        if no_uv:
            msg += f" | {no_uv} mesh'te UV yok!"
            self.report({"WARNING"}, msg)
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class TOOLKIT_OT_remove_unused_slots(_MeshOp, bpy.types.Operator):
    """Seçili tüm mesh'lerde hiçbir yüzün kullanmadığı material slotlarını siler"""

    bl_idname = "toolkit.remove_unused_slots"
    bl_label = "Kullanılmayan Material Slotlarını Sil"

    def execute(self, context):
        removed = 0
        for ob in selected_meshes(context):
            before = len(ob.material_slots)
            if before == 0:
                continue
            with context.temp_override(
                object=ob, active_object=ob, selected_objects=[ob], selected_editable_objects=[ob]
            ):
                bpy.ops.object.material_slot_remove_unused()
            removed += before - len(ob.material_slots)
        self.report({"INFO"}, f"{removed} material slotu silindi")
        return {"FINISHED"}


class ToolkitCleanupSettings(bpy.types.PropertyGroup):
    merge_distance: bpy.props.FloatProperty(name="Mesafe", default=0.0001, min=0.0,
                                            subtype="DISTANCE", precision=5)


class TOOLKIT_PT_mesh_cleanup(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_mesh_cleanup"
    bl_label = "Mesh Temizlik"
    bl_icon_name = "BRUSH_DATA"

    def draw(self, context):
        layout = self.layout
        s = context.scene.toolkit_cleanup

        col = layout.column(align=True)
        col.label(text="Geometri")
        row = col.row(align=True)
        row.prop(s, "merge_distance", text="")
        row.operator(TOOLKIT_OT_merge_by_distance.bl_idname, text="Merge", icon="AUTOMERGE_ON"
                     ).distance = s.merge_distance
        col.operator(TOOLKIT_OT_delete_loose.bl_idname, icon="X")

        col = layout.column(align=True)
        col.label(text="Veri")
        col.operator(TOOLKIT_OT_clear_split_normals.bl_idname, icon="NORMALS_VERTEX_FACE")
        col.operator(TOOLKIT_OT_clean_uv_maps.bl_idname, icon="UV")
        col.operator(TOOLKIT_OT_remove_unused_slots.bl_idname, icon="MATERIAL")


classes = (
    ToolkitCleanupSettings,
    TOOLKIT_OT_clear_split_normals,
    TOOLKIT_OT_merge_by_distance,
    TOOLKIT_OT_delete_loose,
    TOOLKIT_OT_clean_uv_maps,
    TOOLKIT_OT_remove_unused_slots,
    TOOLKIT_PT_mesh_cleanup,
)


def register_extra():
    bpy.types.Scene.toolkit_cleanup = bpy.props.PointerProperty(type=ToolkitCleanupSettings)


def unregister_extra():
    del bpy.types.Scene.toolkit_cleanup
