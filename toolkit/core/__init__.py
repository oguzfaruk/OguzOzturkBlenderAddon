# N panelindeki sekmenin adı
TAB = "Toolkit"

# Sınıf/operatör id prefix'i (bl_idname: "toolkit.xxx", sınıf: TOOLKIT_OT_xxx)
OP_PREFIX = "toolkit"

# Ana panelin bl_idname'i; tüm başlık panelleri bunun altına girer
MAIN_PANEL_ID = "TOOLKIT_PT_main"


def selected_meshes(context):
    """Seçili, düzenlenebilir mesh objeleri."""
    return [o for o in context.selected_objects if o.type == "MESH" and not o.library]


def unique_meshes(objects):
    """Objelerin mesh verileri, tekrarsız (linked kopyalar tek sayılır)."""
    out = []
    for o in objects:
        if o.type == "MESH" and o.data not in out and not o.data.library:
            out.append(o.data)
    return out


class SubPanel:
    """Tüm başlık panelleri için ortak taban.

    Kullanım:
        class TOOLKIT_PT_object(SubPanel, bpy.types.Panel):
            bl_label = "Nesne"
            bl_icon_name = "OBJECT_DATA"   # başlık ikonu (opsiyonel)
            def draw(self, context): ...
    """

    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = TAB
    bl_parent_id = MAIN_PANEL_ID
    bl_options = {"DEFAULT_CLOSED"}
    bl_icon_name = "NONE"

    def draw_header(self, context):
        if self.bl_icon_name != "NONE":
            self.layout.label(icon=self.bl_icon_name)
