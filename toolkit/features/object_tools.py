"""Başlık: Nesne Araçları"""

import bpy
import numpy as np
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
        # Mesh başına bir kez işle: linked kopyalar aynı mesh'i paylaşır,
        # mesh'i iki kez kaydırmak objeleri yerinden oynatır.
        meshes = []
        for ob in context.selected_objects:
            if ob.type == "MESH" and ob.data not in meshes and not ob.data.library:
                meshes.append(ob.data)

        done = 0
        for me in meshes:
            offset = _bottom_center(me)
            if offset is None or offset.length < 1e-9:
                continue

            # mesh'i kullanan TÜM objeler (seçili olmasa bile) görsel olarak yerinde kalmalı
            users = [o for o in bpy.data.objects if o.data == me]
            children = {c: c.matrix_world.copy() for u in users for c in u.children}

            me.transform(Matrix.Translation(-offset))
            me.update()
            for u in users:
                u.matrix_world = u.matrix_world @ Matrix.Translation(offset)
            for c, mw in children.items():
                c.matrix_world = mw
            done += len(users)

        self.report({"INFO"}, f"{done} obje güncellendi")
        return {"FINISHED"}


def _bottom_center(me):
    """Mesh'in local uzayda bounding box alt-orta noktası (modifier'sız)."""
    n = len(me.vertices)
    if n == 0:
        return None
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(n, 3)
    lo, hi = co.min(axis=0), co.max(axis=0)
    return Vector(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]))


class TOOLKIT_PT_object_tools(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_object_tools"
    bl_label = "Nesne Araçları"
    bl_icon_name = "OBJECT_DATA"
    bl_options = set()  # varsayılan açık

    def draw(self, context):
        n = sum(o.type == "MESH" for o in context.selected_objects)
        self.layout.label(text=f"{n} mesh seçili", icon="MESH_DATA")
        col = self.layout.column(align=True)
        col.operator(TOOLKIT_OT_origin_to_bottom.bl_idname, icon="ANCHOR_BOTTOM")


classes = (
    TOOLKIT_OT_origin_to_bottom,
    TOOLKIT_PT_object_tools,
)
