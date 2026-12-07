"""Başlıklar: Export: Unity / Export: Unreal

Her motorun kendi ayarları (klasör, ön ek, seçenekler) ayrı saklanır.
"""

import os
import re

import bpy

from ..core import SubPanel
from .collision import COMPLEX_RE

# Motorlara özel FBX ayarları
FBX_PRESETS = {
    # Unity: "Apply Transform" + FBX_SCALE_ALL -> Unity'de rotation 0, scale 1 gelir
    "UNITY": dict(
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Z",
        axis_up="Y",
        bake_space_transform=True,
        apply_unit_scale=True,
    ),
    # Unreal: FBX birimiyle (1 m = 100 uu) gelir, eksen dönüşümünü Unreal yapar
    "UNREAL": dict(
        apply_scale_options="FBX_SCALE_NONE",
        axis_forward="-Z",
        axis_up="Y",
        bake_space_transform=False,
        apply_unit_scale=True,
        use_tspace=True,
    ),
}

COMMON = dict(
    use_selection=True,
    object_types={"MESH", "ARMATURE", "EMPTY", "OTHER"},
    mesh_smooth_type="FACE",
    add_leaf_bones=False,
    use_armature_deform_only=True,
    path_mode="AUTO",
)

INVALID_CHARS = re.compile(r'[<>:"/\\|?*]')


def _make_settings(name, folder, prefix):
    return type(name, (bpy.types.PropertyGroup,), {"__annotations__": {
        "folder": bpy.props.StringProperty(
            name="Klasör", subtype="DIR_PATH", default=folder,
            description="'//' ile başlarsa .blend dosyasının yanına göre"),
        "mode": bpy.props.EnumProperty(name="Mod", items=(
            ("SEPARATE", "Her Obje Ayrı", "Seçili her obje (ve child'ları) ayrı FBX"),
            ("SINGLE", "Tek Dosya", "Seçimin tamamı tek FBX"),
        )),
        "file_name": bpy.props.StringProperty(name="Dosya Adı", default="Export"),
        "prefix": bpy.props.StringProperty(name="Ön Ek", default=prefix,
                                           description="Dosya adının başına eklenir"),
        "center": bpy.props.BoolProperty(
            name="Orijine Al", default=True,
            description="Export sırasında objeyi 0,0,0'a taşır (sahnedeki yeri değişmez)"),
        "include_children": bpy.props.BoolProperty(
            name="Child'ları Dahil Et", default=True,
            description="Objenin child'larını aynı dosyaya koyar (örn. UCX_ collision)"),
        "apply_modifiers": bpy.props.BoolProperty(name="Modifier'ları Uygula", default=True),
        "triangulate": bpy.props.BoolProperty(name="Üçgenle", default=False),
        "animation": bpy.props.BoolProperty(name="Animasyon", default=False),
    }})


ToolkitExportUnity = _make_settings("ToolkitExportUnity", "//export/unity/", "")
ToolkitExportUnreal = _make_settings("ToolkitExportUnreal", "//export/unreal/", "SM_")

ENGINES = {
    "UNITY": ("Unity", "toolkit_export_unity"),
    "UNREAL": ("Unreal", "toolkit_export_unreal"),
}


def resolve_folder(s):
    folder = s.folder.strip()
    if not folder:
        return None
    if folder.startswith("//") and not bpy.data.filepath:
        return None
    return os.path.normpath(bpy.path.abspath(folder))


def _file_name(s, name):
    if s.prefix and not name.startswith(s.prefix):
        name = s.prefix + name
    return INVALID_CHARS.sub("_", name).strip() or "Export"


def _roots(objects, include_children):
    """Seçimdeki en üst objeler: atası da seçili olan child ayrıca export edilmez."""
    sel = set(objects)
    out = []
    for o in objects:
        p, nested = o.parent, False
        while p and include_children:
            if p in sel:
                nested = True
                break
            p = p.parent
        if not nested:
            out.append(o)
    return out


def run_export(op, context, engine):
    label, attr = ENGINES[engine]
    s = getattr(context.scene, attr)

    folder = resolve_folder(s)
    if folder is None:
        op.report({"ERROR"}, "Klasör seç ya da önce .blend dosyasını kaydet")
        return {"CANCELLED"}
    os.makedirs(folder, exist_ok=True)

    sel = [o for o in context.selected_objects if o.visible_get()]
    if not sel:
        op.report({"WARNING"}, "Seçili (görünür) obje yok")
        return {"CANCELLED"}

    params = dict(COMMON, **FBX_PRESETS[engine])
    params.update(use_mesh_modifiers=s.apply_modifiers, use_triangles=s.triangulate,
                  bake_anim=s.animation)

    if s.mode == "SINGLE":
        jobs = [(_file_name(s, s.file_name), None, sel)]
    else:
        jobs = []
        for r in _roots(sel, s.include_children):
            group = [r]
            if s.include_children:
                # gizli child'lar da (örn. LOD1+, collision) dosyaya girer;
                # sadece monitör ikonuyla kapatılmış / view layer dışı olanlar hariç
                group += [c for c in r.children_recursive
                          if c.name in context.view_layer.objects and not c.hide_viewport
                          # Unreal: complex collision mesh ana FBX'e girerse görünen
                          # mesh'le birleşir; o ayrı export edilir
                          and not (engine == "UNREAL" and COMPLEX_RE.search(c.name))]
            jobs.append((_file_name(s, r.name), r, group))

    vl = context.view_layer
    old_active = vl.objects.active
    written = []
    unhidden = []
    try:
        for fname, root, group in jobs:
            for o in context.selected_objects:
                o.select_set(False)
            for o in group:
                if o.hide_get():
                    o.hide_set(False)
                    unhidden.append(o)
                o.select_set(True)
            vl.objects.active = group[0]

            saved = None
            if s.center and root is not None:
                saved = root.matrix_world.copy()
                mw = saved.copy()
                mw.translation = (0.0, 0.0, 0.0)
                root.matrix_world = mw
                vl.update()
            try:
                path = os.path.join(folder, fname + ".fbx")
                bpy.ops.export_scene.fbx(filepath=path, **params)
                written.append(path)
            finally:
                if saved is not None:
                    root.matrix_world = saved
                    vl.update()
    finally:
        for o in context.selected_objects:
            o.select_set(False)
        for o in unhidden:
            o.hide_set(True)
        for o in sel:
            o.select_set(True)
        vl.objects.active = old_active

    op.report({"INFO"}, f"{label}: {len(written)} FBX -> {folder}")
    return {"FINISHED"}


class _ExportOp:
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(context.selected_objects)


class TOOLKIT_OT_export_unity(_ExportOp, bpy.types.Operator):
    """Seçimi Unity ayarlarıyla FBX olarak export eder"""

    bl_idname = "toolkit.export_unity"
    bl_label = "Unity'ye Export"

    def execute(self, context):
        return run_export(self, context, "UNITY")


class TOOLKIT_OT_export_unreal(_ExportOp, bpy.types.Operator):
    """Seçimi Unreal ayarlarıyla FBX olarak export eder"""

    bl_idname = "toolkit.export_unreal"
    bl_label = "Unreal'a Export"

    def execute(self, context):
        return run_export(self, context, "UNREAL")


class TOOLKIT_OT_open_export_folder(bpy.types.Operator):
    """Export klasörünü dosya gezgininde açar"""

    bl_idname = "toolkit.open_export_folder"
    bl_label = "Klasörü Aç"

    engine: bpy.props.StringProperty()

    def execute(self, context):
        s = getattr(context.scene, ENGINES[self.engine][1])
        folder = resolve_folder(s)
        if not folder:
            self.report({"ERROR"}, "Klasör seç ya da önce .blend dosyasını kaydet")
            return {"CANCELLED"}
        os.makedirs(folder, exist_ok=True)
        bpy.ops.wm.path_open(filepath=folder)
        return {"FINISHED"}


def _draw_settings(layout, context, engine, op_idname, icon):
    s = getattr(context.scene, ENGINES[engine][1])

    row = layout.row(align=True)
    row.prop(s, "folder", text="")
    row.operator(TOOLKIT_OT_open_export_folder.bl_idname, text="", icon="FILE_FOLDER"
                 ).engine = engine
    if s.folder.startswith("//") and not bpy.data.filepath:
        layout.label(text=".blend kaydedilmemiş: mutlak klasör seç", icon="ERROR")

    layout.row().prop(s, "mode", expand=True)
    if s.mode == "SINGLE":
        layout.prop(s, "file_name")
    layout.prop(s, "prefix")

    col = layout.column(align=True)
    row = col.row(align=True)
    sub = row.row(align=True)
    sub.enabled = s.mode == "SEPARATE"
    sub.prop(s, "center", toggle=True)
    row.prop(s, "include_children", toggle=True)
    row = col.row(align=True)
    row.prop(s, "apply_modifiers", toggle=True)
    row.prop(s, "triangulate", toggle=True)
    col.prop(s, "animation", toggle=True)

    sel = [o for o in context.selected_objects if o.visible_get()]
    n = 1 if s.mode == "SINGLE" else len(_roots(sel, s.include_children))
    layout.operator(op_idname, text=f"{ENGINES[engine][0]}: {n} FBX Export", icon=icon)


class TOOLKIT_PT_export_unity(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_export_unity"
    bl_label = "Export: Unity"
    bl_icon_name = "EXPORT"

    def draw(self, context):
        _draw_settings(self.layout, context, "UNITY", TOOLKIT_OT_export_unity.bl_idname, "EXPORT")


class TOOLKIT_PT_export_unreal(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_export_unreal"
    bl_label = "Export: Unreal"
    bl_icon_name = "EXPORT"

    def draw(self, context):
        _draw_settings(self.layout, context, "UNREAL", TOOLKIT_OT_export_unreal.bl_idname, "EXPORT")


classes = (
    ToolkitExportUnity,
    ToolkitExportUnreal,
    TOOLKIT_OT_export_unity,
    TOOLKIT_OT_export_unreal,
    TOOLKIT_OT_open_export_folder,
    TOOLKIT_PT_export_unity,
    TOOLKIT_PT_export_unreal,
)


def register_extra():
    bpy.types.Scene.toolkit_export_unity = bpy.props.PointerProperty(type=ToolkitExportUnity)
    bpy.types.Scene.toolkit_export_unreal = bpy.props.PointerProperty(type=ToolkitExportUnreal)


def unregister_extra():
    del bpy.types.Scene.toolkit_export_unity
    del bpy.types.Scene.toolkit_export_unreal
