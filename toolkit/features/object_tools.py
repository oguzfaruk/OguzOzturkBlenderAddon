"""Başlık: Nesne Araçları"""

import bpy
from mathutils import Matrix, Vector

from ..core import SubPanel


class TOOLKIT_OT_origin_to_bottom(bpy.types.Operator):
    """Seçili mesh'lerin origin'ini bounding box'ın alt-ortasına taşır"""

    bl_idname = "toolkit.origin_to_bottom"
    bl_label = "Origin'i Tabana Al"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and any(
            o.type == "MESH" for o in context.selected_objects
        )

    def execute(self, context):
        done = 0
        for ob in context.selected_objects:
            if ob.type != "MESH":
                continue
            corners = [Vector(c) for c in ob.bound_box]
            offset = Vector((
                sum(c.x for c in corners) / 8,
                sum(c.y for c in corners) / 8,
                min(c.z for c in corners),
            ))
            if offset.length < 1e-9:
                continue

            # çocuklar yerinde kalsın
            children = [(c, c.matrix_world.copy()) for c in ob.children]

            ob.data.transform(Matrix.Translation(-offset))
            ob.matrix_world = ob.matrix_world @ Matrix.Translation(offset)
            ob.data.update()

            for c, mw in children:
                c.matrix_world = mw
            done += 1

        self.report({"INFO"}, f"{done} nesne güncellendi")
        return {"FINISHED"}


class TOOLKIT_PT_object_tools(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_object_tools"
    bl_label = "Nesne Araçları"
    bl_icon_name = "OBJECT_DATA"
    bl_options = set()  # varsayılan açık

    def draw(self, context):
        col = self.layout.column(align=True)
        col.operator(TOOLKIT_OT_origin_to_bottom.bl_idname, icon="ANCHOR_BOTTOM")


classes = (
    TOOLKIT_OT_origin_to_bottom,
    TOOLKIT_PT_object_tools,
)
