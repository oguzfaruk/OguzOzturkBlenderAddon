"""Başlık: Shading"""

import math
import os

import bpy

from ..core import SubPanel

PRESETS = (30, 45, 60)


def _selected_meshes(context):
    return [o for o in context.selected_objects if o.type == "MESH"]


class TOOLKIT_OT_auto_smooth(bpy.types.Operator):
    """Seçili tüm mesh'lere verilen açıyla Shade Auto Smooth uygular"""

    bl_idname = "toolkit.auto_smooth"
    bl_label = "Shade Auto Smooth"
    bl_options = {"REGISTER", "UNDO"}

    angle: bpy.props.FloatProperty(
        name="Açı",
        subtype="ANGLE",
        default=math.radians(30),
        min=0.0,
        max=math.pi,
    )

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(_selected_meshes(context))

    def execute(self, context):
        group = _smooth_group()
        if group is None:
            self.report({"ERROR"}, "Smooth by Angle node grubu bulunamadı")
            return {"CANCELLED"}

        count = 0
        smoothed = set()
        for ob in _selected_meshes(context):
            if ob.library:
                continue
            if ob.data not in smoothed and not ob.data.library:
                ob.data.shade_smooth()
                smoothed.add(ob.data)

            # varsa mevcut modifier'ı güncelle, iki kez basınca çoğalmasın
            mod = next((m for m in ob.modifiers if m.type == "NODES" and m.node_group
                        and m.node_group.name.startswith(GROUP_NAME)), None)
            if mod is None:
                mod = ob.modifiers.new(GROUP_NAME, "NODES")
                mod.node_group = group
                mod.use_pin_to_last = True
            mod[ANGLE_INPUT] = self.angle
            ob.update_tag()
            count += 1

        self.report({"INFO"}, f"{count} mesh: Auto Smooth {math.degrees(self.angle):.0f}°")
        return {"FINISHED"}


GROUP_NAME = "Smooth by Angle"
ANGLE_INPUT = "Input_1"


def _smooth_group():
    """Blender'ın kendi 'Smooth by Angle' node grubunu bul, yoksa essentials'tan yükle."""
    for ng in bpy.data.node_groups:
        if ng.name.startswith(GROUP_NAME) and not ng.library:
            return ng
    path = os.path.join(bpy.utils.system_resource("DATAFILES"),
                        "assets", "geometry_nodes", "smooth_by_angle.blend")
    if not os.path.exists(path):
        return None
    with bpy.data.libraries.load(path) as (src, dst):
        dst.node_groups = [n for n in src.node_groups if n == GROUP_NAME]
    return dst.node_groups[0] if dst.node_groups else None


class TOOLKIT_PT_shading(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_shading"
    bl_label = "Shading"
    bl_icon_name = "SHADING_RENDERED"
    bl_options = set()

    def draw(self, context):
        layout = self.layout
        layout.label(text=f"{len(_selected_meshes(context))} mesh seçili", icon="MESH_DATA")

        layout.label(text="Shade Auto Smooth")
        row = layout.row(align=True)
        for deg in PRESETS:
            op = row.operator(TOOLKIT_OT_auto_smooth.bl_idname, text=f"{deg}°")
            op.angle = math.radians(deg)

        row = layout.row(align=True)
        row.prop(context.scene, "toolkit_smooth_angle", text="Özel")
        op = row.operator(TOOLKIT_OT_auto_smooth.bl_idname, text="Uygula")
        op.angle = context.scene.toolkit_smooth_angle


classes = (
    TOOLKIT_OT_auto_smooth,
    TOOLKIT_PT_shading,
)


def register_extra():
    bpy.types.Scene.toolkit_smooth_angle = bpy.props.FloatProperty(
        name="Özel Açı",
        subtype="ANGLE",
        default=math.radians(30),
        min=0.0,
        max=math.pi,
    )


def unregister_extra():
    del bpy.types.Scene.toolkit_smooth_angle
