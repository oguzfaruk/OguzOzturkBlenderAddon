"""Başlık: Mesh Temizlik"""

import bpy

from ..core import SubPanel


def _selected_meshes(context):
    return [o for o in context.selected_objects if o.type == "MESH"]


class TOOLKIT_OT_clear_split_normals(bpy.types.Operator):
    """Seçili tüm mesh'lerin Custom Split Normals verisini temizler"""

    bl_idname = "toolkit.clear_split_normals"
    bl_label = "Clear Custom Split Normals"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(_selected_meshes(context))

    def execute(self, context):
        cleared = 0
        seen = set()
        for ob in _selected_meshes(context):
            me = ob.data
            # aynı mesh'i paylaşan (linked) objelerde tek sefer yeter
            if me in seen or me.library or not me.has_custom_normals:
                continue
            seen.add(me)
            with context.temp_override(
                object=ob, active_object=ob, selected_objects=[ob], selected_editable_objects=[ob]
            ):
                bpy.ops.mesh.customdata_custom_splitnormals_clear()
            if not me.has_custom_normals:
                cleared += 1

        self.report({"INFO"}, f"{cleared} mesh'ten custom normals temizlendi")
        return {"FINISHED"}


class TOOLKIT_PT_mesh_cleanup(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_mesh_cleanup"
    bl_label = "Mesh Temizlik"
    bl_icon_name = "BRUSH_DATA"
    bl_options = set()

    def draw(self, context):
        layout = self.layout
        n = len(_selected_meshes(context))
        layout.label(text=f"{n} mesh seçili", icon="MESH_DATA")
        col = layout.column(align=True)
        col.operator(TOOLKIT_OT_clear_split_normals.bl_idname, icon="NORMALS_VERTEX_FACE")


classes = (
    TOOLKIT_OT_clear_split_normals,
    TOOLKIT_PT_mesh_cleanup,
)
