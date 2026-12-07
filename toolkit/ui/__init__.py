import bpy

from ..core import TAB, MAIN_PANEL_ID
from . import updater

VERSION = updater.installed_version()


class TOOLKIT_PT_main(bpy.types.Panel):
    bl_idname = MAIN_PANEL_ID
    bl_label = "Toolkit"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = TAB

    def draw_header_preset(self, context):
        row = self.layout.row(align=True)
        row.label(text=f"v{VERSION}")
        row.operator(updater.TOOLKIT_OT_update.bl_idname, text="", icon="FILE_REFRESH")

    def draw(self, context):
        layout = self.layout
        status = updater.get_status()
        if status:
            layout.label(text=status, icon="INFO")

        sel = context.selected_objects
        if not sel:
            layout.label(text="Seçim yok", icon="INFO")
            return

        meshes = [o for o in sel if o.type == "MESH"]
        # tris = loops - 2 * polygons (her n-gon n-2 üçgen) -> objede O(1)
        tris = sum(len(o.data.loops) - 2 * len(o.data.polygons) for o in meshes)
        verts = sum(len(o.data.vertices) for o in meshes)

        col = layout.column(align=True)
        col.label(text=f"{len(sel)} obje seçili ({len(meshes)} mesh)", icon="RESTRICT_SELECT_OFF")
        row = col.row()
        row.label(text=f"Tris: {tris:,}", icon="MESH_DATA")
        row.label(text=f"Verts: {verts:,}")
        if any(_changes_geometry(m) for o in meshes for m in o.modifiers):
            col.label(text="Modifier'lar sayıma dahil değil", icon="MODIFIER")


def _changes_geometry(mod):
    if not mod.show_viewport:
        return False
    # Smooth by Angle sadece shading'i değiştirir, sayıyı etkilemez
    if mod.type == "NODES" and mod.node_group and mod.node_group.name.startswith("Smooth by Angle"):
        return False
    return True


classes = (*updater.classes, TOOLKIT_PT_main)

register, unregister = bpy.utils.register_classes_factory(classes)
