import bpy

from ..core import TAB, MAIN_PANEL_ID


class TOOLKIT_PT_main(bpy.types.Panel):
    bl_idname = MAIN_PANEL_ID
    bl_label = "Toolkit"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = TAB

    def draw(self, context):
        layout = self.layout
        ob = context.active_object
        row = layout.row()
        if ob:
            row.label(text=ob.name, icon="OBJECT_DATA")
            row.label(text=f"{len(context.selected_objects)} seçili")
        else:
            row.label(text="Aktif nesne yok", icon="INFO")


classes = (TOOLKIT_PT_main,)

register, unregister = bpy.utils.register_classes_factory(classes)
