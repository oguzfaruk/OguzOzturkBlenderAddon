"""Başlık: Nesne Araçları"""

import bpy
import numpy as np
from mathutils import Matrix, Vector

from ..core import SubPanel, selected_meshes, unique_meshes


class TOOLKIT_OT_origin_to_bottom(bpy.types.Operator):
    """Seçili mesh'lerin origin'ini bounding box'ın alt-ortasına taşır"""

    bl_idname = "toolkit.origin_to_bottom"
    bl_label = "Origin'i Tabana Al"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(selected_meshes(context))

    def execute(self, context):
        # Mesh başına bir kez işle: linked kopyalar aynı mesh'i paylaşır,
        # mesh'i iki kez kaydırmak objeleri yerinden oynatır.
        done = 0
        for me in unique_meshes(context.selected_objects):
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


class TOOLKIT_OT_apply_transforms(bpy.types.Operator):
    """Seçili tüm objelere transform uygular. Linked (paylaşılan) mesh'ler
    otomatik olarak tekilleştirilir, Blender'ın 'multi user' hatası çıkmaz"""

    bl_idname = "toolkit.apply_transforms"
    bl_label = "Transform Uygula"
    bl_options = {"REGISTER", "UNDO"}

    location: bpy.props.BoolProperty(name="Location", default=False)
    rotation: bpy.props.BoolProperty(name="Rotation", default=True)
    scale: bpy.props.BoolProperty(name="Scale", default=True)

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(context.selected_editable_objects)

    def execute(self, context):
        if not (self.location or self.rotation or self.scale):
            self.report({"WARNING"}, "Hiçbir transform seçili değil")
            return {"CANCELLED"}
        obs = list(context.selected_editable_objects)
        isolated = self._isolate_shared_data(obs)
        with context.temp_override(
            selected_editable_objects=obs, selected_objects=obs,
            active_object=obs[0], object=obs[0],
        ):
            bpy.ops.object.transform_apply(
                location=self.location, rotation=self.rotation, scale=self.scale,
                isolate_users=True,
            )
        parts = [n for n, on in (("Location", self.location), ("Rotation", self.rotation),
                                 ("Scale", self.scale)) if on]
        msg = f"{len(obs)} obje: {' + '.join(parts)} uygulandı"
        if isolated:
            msg += f" ({isolated} linked obje tekilleştirildi)"
        self.report({"INFO"}, msg)
        return {"FINISHED"}

    def _applied_matrix(self, ob):
        loc, rot, sca = ob.matrix_basis.decompose()
        m = Matrix.Identity(4)
        if self.location:
            m = Matrix.Translation(loc) @ m
        if self.rotation:
            m = m @ rot.to_matrix().to_4x4()
        if self.scale:
            m = m @ Matrix.Diagonal(sca.to_4d())
        return m

    def _isolate_shared_data(self, obs):
        """Paylaşılan veriyi sadece gerektiğinde kopyalar: veri seçim dışındaki
        objelerce de kullanılıyorsa ya da seçili kullanıcıların uygulanacak
        transformları farklıysa. Aynıysa paylaşım korunur."""
        groups = {}
        for o in obs:
            if o.data is not None and o.data.users > 1:
                groups.setdefault(o.data.as_pointer(), []).append(o)
        isolated = 0
        for users in groups.values():
            data = users[0].data
            all_users = [o for o in bpy.data.objects if o.data == data]
            m0 = self._applied_matrix(users[0])
            same = all(
                all(abs(a - b) < 1e-6 for ra, rb in zip(self._applied_matrix(u), m0)
                    for a, b in zip(ra, rb))
                for u in users[1:]
            )
            if same and len(all_users) == len(users):
                continue
            for u in users:
                u.data = data.copy()
                isolated += 1
        return isolated


class ToolkitApplySettings(bpy.types.PropertyGroup):
    location: bpy.props.BoolProperty(name="Location", default=False)
    rotation: bpy.props.BoolProperty(name="Rotation", default=True)
    scale: bpy.props.BoolProperty(name="Scale", default=True)


class TOOLKIT_PT_object_tools(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_object_tools"
    bl_label = "Nesne Araçları"
    bl_icon_name = "OBJECT_DATA"
    bl_options = set()  # varsayılan açık

    def draw(self, context):
        layout = self.layout
        layout.operator(TOOLKIT_OT_origin_to_bottom.bl_idname, icon="ANCHOR_BOTTOM")

        s = context.scene.toolkit_apply
        box = layout.box()
        row = box.row(align=True)
        row.prop(s, "location", toggle=True)
        row.prop(s, "rotation", toggle=True)
        row.prop(s, "scale", toggle=True)
        op = box.operator(TOOLKIT_OT_apply_transforms.bl_idname, icon="CHECKMARK")
        op.location, op.rotation, op.scale = s.location, s.rotation, s.scale


classes = (
    ToolkitApplySettings,
    TOOLKIT_OT_origin_to_bottom,
    TOOLKIT_OT_apply_transforms,
    TOOLKIT_PT_object_tools,
)


def register_extra():
    bpy.types.Scene.toolkit_apply = bpy.props.PointerProperty(type=ToolkitApplySettings)


def unregister_extra():
    del bpy.types.Scene.toolkit_apply
