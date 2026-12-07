"""Başlık: İsimlendirme"""

import bpy

from ..core import SubPanel


class ToolkitNamingSettings(bpy.types.PropertyGroup):
    prefix: bpy.props.StringProperty(name="Ön Ek")
    suffix: bpy.props.StringProperty(name="Son Ek")
    find: bpy.props.StringProperty(name="Bul")
    replace: bpy.props.StringProperty(name="Değiştir")
    base: bpy.props.StringProperty(name="Ad", default="Object")
    start: bpy.props.IntProperty(name="Başlangıç", default=1, min=0)
    padding: bpy.props.IntProperty(name="Hane", default=2, min=1, max=6)
    sort: bpy.props.EnumProperty(
        name="Sıra",
        items=(
            ("NAME", "Ada Göre", "Mevcut ada göre alfabetik"),
            ("X", "X", "X konumuna göre (soldan sağa)"),
            ("Y", "Y", "Y konumuna göre"),
            ("Z", "Z", "Z konumuna göre (aşağıdan yukarı)"),
        ),
    )
    sync_data: bpy.props.BoolProperty(
        name="Mesh adını da eşitle", default=True,
        description="İsim değişince mesh verisinin adını da obje adı yap",
    )


def sync_data_names(objects):
    """Obje verisinin (mesh, curve...) adını obje adı yapar. Paylaşılan veride ilk obje kazanır."""
    seen, done = set(), 0
    for o in objects:
        d = o.data
        if d is None or d.library or d.as_pointer() in seen:
            continue
        seen.add(d.as_pointer())
        if d.name != o.name:
            d.name = o.name
            done += 1
    return done


def _rename(objects, new_names):
    # iki aşama: önce geçici adlar, sonra asıl adlar.
    # Böylece kendi aralarında yer değiştiren adlar ".001" almaz.
    for i, o in enumerate(objects):
        o.name = f"__tk_tmp_{i}"
    for o, n in zip(objects, new_names):
        o.name = n


class TOOLKIT_OT_rename(bpy.types.Operator):
    """Seçili objeleri toplu yeniden adlandırır"""

    bl_idname = "toolkit.rename"
    bl_label = "Toplu Yeniden Adlandır"
    bl_options = {"REGISTER", "UNDO"}

    mode: bpy.props.EnumProperty(items=(
        ("AFFIX", "Ön/Son Ek", ""),
        ("REPLACE", "Bul/Değiştir", ""),
        ("NUMBER", "Numarala", ""),
    ))

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(context.selected_objects)

    def execute(self, context):
        s = context.scene.toolkit_naming
        obs = [o for o in context.selected_objects if not o.library]

        if self.mode == "AFFIX":
            names = []
            for o in obs:
                n = o.name
                if s.prefix and not n.startswith(s.prefix):
                    n = s.prefix + n
                if s.suffix and not n.endswith(s.suffix):
                    n = n + s.suffix
                names.append(n)
        elif self.mode == "REPLACE":
            if not s.find:
                self.report({"WARNING"}, "'Bul' alanı boş")
                return {"CANCELLED"}
            names = [o.name.replace(s.find, s.replace) or o.name for o in obs]
        else:
            if not s.base:
                self.report({"WARNING"}, "'Ad' alanı boş")
                return {"CANCELLED"}
            if s.sort == "NAME":
                obs.sort(key=lambda o: o.name)
            else:
                axis = "XYZ".index(s.sort)
                obs.sort(key=lambda o: o.matrix_world.translation[axis])
            names = [f"{s.base}_{str(s.start + i).zfill(s.padding)}" for i in range(len(obs))]

        changed = sum(o.name != n for o, n in zip(obs, names))
        _rename(obs, names)
        if s.sync_data:
            sync_data_names(obs)
        self.report({"INFO"}, f"{changed} obje yeniden adlandırıldı")
        return {"FINISHED"}


class TOOLKIT_OT_sync_data_names(bpy.types.Operator):
    """Seçili objelerin mesh (veri) adını obje adıyla aynı yapar"""

    bl_idname = "toolkit.sync_data_names"
    bl_label = "Obje Adı → Mesh Adı"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects)

    def execute(self, context):
        n = sync_data_names(context.selected_objects)
        self.report({"INFO"}, f"{n} veri adı güncellendi")
        return {"FINISHED"}


class TOOLKIT_PT_naming(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_naming"
    bl_label = "İsimlendirme"
    bl_icon_name = "SORTALPHA"

    def draw(self, context):
        layout = self.layout
        s = context.scene.toolkit_naming

        box = layout.box()
        row = box.row(align=True)
        row.prop(s, "prefix", text="")
        row.prop(s, "suffix", text="")
        box.operator(TOOLKIT_OT_rename.bl_idname, text="Ön/Son Ek Ekle").mode = "AFFIX"

        box = layout.box()
        row = box.row(align=True)
        row.prop(s, "find", text="", icon="VIEWZOOM")
        row.prop(s, "replace", text="")
        box.operator(TOOLKIT_OT_rename.bl_idname, text="Bul ve Değiştir").mode = "REPLACE"

        box = layout.box()
        box.prop(s, "base")
        row = box.row(align=True)
        row.prop(s, "start")
        row.prop(s, "padding")
        box.row().prop(s, "sort", expand=True)
        box.label(text=f"Örnek: {s.base}_{str(s.start).zfill(s.padding)}")
        box.operator(TOOLKIT_OT_rename.bl_idname, text="Numarala").mode = "NUMBER"

        layout.prop(s, "sync_data")
        layout.separator()
        layout.operator(TOOLKIT_OT_sync_data_names.bl_idname, icon="MESH_DATA")


classes = (
    ToolkitNamingSettings,
    TOOLKIT_OT_rename,
    TOOLKIT_OT_sync_data_names,
    TOOLKIT_PT_naming,
)


def register_extra():
    bpy.types.Scene.toolkit_naming = bpy.props.PointerProperty(type=ToolkitNamingSettings)


def unregister_extra():
    del bpy.types.Scene.toolkit_naming
