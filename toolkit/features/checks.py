"""Başlık: Kontrol (game-ready)"""

import bmesh
import bpy
import numpy as np

from ..core import SubPanel

# key, etiket, ikon
CHECKS = (
    ("SCALE", "Uygulanmamış scale", "CON_SIZELIKE"),
    ("NEG_SCALE", "Negatif scale", "MOD_MIRROR"),
    ("ROTATION", "Uygulanmamış rotation", "CON_ROTLIKE"),
    ("NGON", "N-gon içeriyor", "MESH_ICOSPHERE"),
    ("NO_UV", "UV map yok", "UV"),
    ("MULTI_UV", "Birden fazla UV map", "GROUP_UVS"),
    ("NO_MAT", "Material atanmamış", "MATERIAL"),
    ("EMPTY_SLOT", "Boş material slotu", "NODE_MATERIAL"),
)


def _issues(ob):
    found = set()
    s = ob.scale
    if any(abs(v - 1.0) > 1e-4 for v in s):
        found.add("SCALE")
    if any(v < 0 for v in s):
        found.add("NEG_SCALE")

    if ob.rotation_mode == "QUATERNION":
        rotated = ob.rotation_quaternion.angle > 1e-4
    elif ob.rotation_mode == "AXIS_ANGLE":
        rotated = abs(ob.rotation_axis_angle[0]) > 1e-4
    else:
        rotated = any(abs(v) > 1e-4 for v in ob.rotation_euler)
    if rotated:
        found.add("ROTATION")

    me = ob.data
    n = len(me.polygons)
    if n:
        lt = np.empty(n, dtype=np.int32)
        me.polygons.foreach_get("loop_total", lt)
        if (lt > 4).any():
            found.add("NGON")

    if len(me.uv_layers) == 0:
        found.add("NO_UV")
    elif len(me.uv_layers) > 1:
        found.add("MULTI_UV")

    if not ob.material_slots:
        found.add("NO_MAT")
    elif any(sl.material is None for sl in ob.material_slots):
        found.add("EMPTY_SLOT")
    return found


class ToolkitCheckItem(bpy.types.PropertyGroup):
    key: bpy.props.StringProperty()
    label: bpy.props.StringProperty()
    icon: bpy.props.StringProperty()
    names: bpy.props.StringProperty()  # "\n" ile ayrılmış obje adları
    count: bpy.props.IntProperty()


def _is_collision(o):
    from .collision import COLLISION_RE
    return bool(COLLISION_RE.search(o.name))


def _targets(context):
    sel = [o for o in context.selected_objects if o.type == "MESH" and not _is_collision(o)]
    if sel:
        return sel, "seçim"
    return [o for o in context.visible_objects if o.type == "MESH" and not _is_collision(o)], "sahne"


class TOOLKIT_OT_run_checks(bpy.types.Operator):
    """Seçili mesh'leri (seçim yoksa sahnedeki görünür tüm mesh'leri) game-ready açısından kontrol eder"""

    bl_idname = "toolkit.run_checks"
    bl_label = "Kontrol Et"

    def execute(self, context):
        # Edit Mode'daki değişiklikler mesh verisine yazılsın, yoksa eski hali ölçülür
        for ob in context.objects_in_mode_unique_data:
            ob.update_from_editmode()
        targets, scope = _targets(context)
        hits = {k: [] for k, _, _ in CHECKS}
        for ob in targets:
            for k in _issues(ob):
                hits[k].append(ob.name)

        items = context.scene.toolkit_checks
        items.clear()
        for key, label, icon in CHECKS:
            if hits[key]:
                it = items.add()
                it.key, it.label, it.icon = key, label, icon
                it.names = "\n".join(hits[key])
                it.count = len(hits[key])
        context.scene.toolkit_checks_count = len(targets)

        bad = len({n for v in hits.values() for n in v})
        if bad:
            self.report({"WARNING"}, f"{len(targets)} mesh ({scope}) içinde {bad} sorunlu obje")
        else:
            self.report({"INFO"}, f"{len(targets)} mesh ({scope}): sorun yok")
        return {"FINISHED"}


class TOOLKIT_OT_check_select(bpy.types.Operator):
    """Bu sorunu taşıyan objeleri seç"""

    bl_idname = "toolkit.check_select"
    bl_label = "Seç"
    bl_options = {"REGISTER", "UNDO"}

    key: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"}

    @classmethod
    def description(cls, context, props):
        if props.key == "NGON":
            return ("Object Mode: n-gon içeren objeleri seçer\n"
                    "Edit Mode: düzenlenen mesh'lerdeki n-gon yüzleri seçer")
        return "Bu sorunu taşıyan objeleri seç (Object Mode)"

    def execute(self, context):
        if context.mode == "EDIT_MESH":
            if self.key != "NGON":
                self.report({"WARNING"}, "Obje seçimi için Object Mode'a geç")
                return {"CANCELLED"}
            return self._select_ngon_faces(context)

        it = next((i for i in context.scene.toolkit_checks if i.key == self.key), None)
        if it is None:
            return {"CANCELLED"}
        vl = context.view_layer
        for o in context.selected_objects:
            o.select_set(False)
        picked = []
        for name in it.names.split("\n"):
            o = vl.objects.get(name)
            if o and o.visible_get():
                o.select_set(True)
                picked.append(o)
        if picked:
            vl.objects.active = picked[0]
        self.report({"INFO"}, f"{len(picked)} obje seçildi")
        return {"FINISHED"}

    def _select_ngon_faces(self, context):
        context.tool_settings.mesh_select_mode = (False, False, True)
        total = 0
        for ob in context.objects_in_mode_unique_data:
            bm = bmesh.from_edit_mesh(ob.data)
            bm.select_mode = {"FACE"}
            for f in bm.faces:
                f.select_set(False)
            for f in bm.faces:
                if len(f.verts) > 4 and not f.hide:
                    f.select_set(True)
                    total += 1
            bm.select_flush_mode()
            bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
        if total:
            self.report({"INFO"}, f"{total} n-gon yüz seçildi")
        else:
            self.report({"INFO"}, "Düzenlenen mesh'lerde n-gon yok")
        return {"FINISHED"}


class TOOLKIT_PT_checks(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_checks"
    bl_label = "Kontrol"
    bl_icon_name = "CHECKMARK"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        has_sel = any(o.type == "MESH" for o in context.selected_objects)
        layout.operator(TOOLKIT_OT_run_checks.bl_idname,
                        text="Seçimi Kontrol Et" if has_sel else "Sahneyi Kontrol Et",
                        icon="VIEWZOOM")

        if scene.toolkit_checks_count < 0:
            return
        if not scene.toolkit_checks:
            layout.label(text=f"Sorun yok ({scene.toolkit_checks_count} mesh)", icon="CHECKMARK")
            return
        edit = context.mode == "EDIT_MESH"
        col = layout.column(align=True)
        for it in scene.toolkit_checks:
            row = col.row(align=True)
            row.label(text=f"{it.label}: {it.count}", icon=it.icon)
            if edit and it.key == "NGON":
                row.operator(TOOLKIT_OT_check_select.bl_idname, text="Yüzleri Seç",
                             icon="FACESEL").key = it.key
            else:
                sub = row.row(align=True)
                sub.enabled = not edit
                sub.operator(TOOLKIT_OT_check_select.bl_idname, text="",
                             icon="RESTRICT_SELECT_OFF").key = it.key
        layout.label(text="Düzelttikten sonra tekrar kontrol et", icon="INFO")


classes = (
    ToolkitCheckItem,
    TOOLKIT_OT_run_checks,
    TOOLKIT_OT_check_select,
    TOOLKIT_PT_checks,
)


def register_extra():
    bpy.types.Scene.toolkit_checks = bpy.props.CollectionProperty(type=ToolkitCheckItem)
    bpy.types.Scene.toolkit_checks_count = bpy.props.IntProperty(default=-1)


def unregister_extra():
    del bpy.types.Scene.toolkit_checks
    del bpy.types.Scene.toolkit_checks_count
