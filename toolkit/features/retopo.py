"""Başlık: Retopo

Relax Fırçası: Edit Mode'da fırçayla gezdirdiğin yerdeki vertex'leri komşularının
ortalamasına doğru gevşetir, sonra hedef yüzeye (high-poly) geri yapıştırır.
Böylece retopo aralıkları düzelirken şekil bozulmaz.
"""

import math

import bmesh
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from ..core import SubPanel

CLIP_EPS = 1e-4  # mirror clipping: merkez çizgisinde sayılacak mesafe


class ToolkitRetopoSettings(bpy.types.PropertyGroup):
    target: bpy.props.PointerProperty(
        name="Hedef Yüzey", type=bpy.types.Object,
        poll=lambda self, o: o.type == "MESH",
        description="Vertex'lerin yapışacağı high-poly. Boşsa mesh kendi yüzeyinde kayar",
    )
    radius: bpy.props.IntProperty(name="Yarıçap", default=60, min=5, max=1000, subtype="PIXEL")
    strength: bpy.props.FloatProperty(name="Güç", default=0.5, min=0.01, max=1.0, subtype="FACTOR")
    pin_boundary: bpy.props.BoolProperty(
        name="Açık Kenarları Sabitle", default=True,
        description="Kapalı: açık kenardaki vertex'ler kenar boyunca kayar")
    front_only: bpy.props.BoolProperty(
        name="Sadece Önden Görünen", default=True,
        description="Arka yüze bakan vertex'leri etkileme")


# ---------------------------------------------------------------- çekirdek

class SurfaceProjector:
    """Noktayı hedef yüzeyin en yakın noktasına yapıştırır (obje local uzayında)."""

    def __init__(self, ob, bm, target, depsgraph):
        if target is not None and target != ob:
            self.bvh = BVHTree.FromObject(target, depsgraph)
            surf_mw = target.matrix_world
        else:
            # hedef yoksa: mevcut halinin kopyası üzerinde kayar (şekil korunur)
            self.bvh = BVHTree.FromBMesh(bm)
            surf_mw = ob.matrix_world
        # ob local -> yüzey local ve geri
        self.to_surf = surf_mw.inverted_safe() @ ob.matrix_world
        self.from_surf = ob.matrix_world.inverted_safe() @ surf_mw

    def __call__(self, co):
        hit = self.bvh.find_nearest(self.to_surf @ co)[0]
        return self.from_surf @ hit if hit is not None else co


def mirror_clip_axes(ob):
    axes = set()
    for m in ob.modifiers:
        if m.type == "MIRROR" and m.use_clip and m.show_viewport:
            axes |= {i for i in range(3) if m.use_axis[i]}
    return axes


def relax_verts(bm, weights, strength, pin_boundary, project, clip_axes=()):
    """weights: {vert_index: 0..1 falloff}. Jacobi adımı: önce hepsi hesaplanır, sonra yazılır."""
    bm.verts.ensure_lookup_table()
    updates = []
    for i, w in weights.items():
        v = bm.verts[i]
        if v.hide or not v.link_edges:
            continue
        if v.is_boundary:
            if pin_boundary:
                continue
            nbs = [e.other_vert(v).co for e in v.link_edges if e.is_boundary]
        else:
            nbs = [e.other_vert(v).co for e in v.link_edges]
        if not nbs:
            continue
        avg = sum(nbs, Vector()) / len(nbs)
        updates.append((v, v.co.lerp(avg, strength * w)))

    for v, p in updates:
        on_center = [a for a in clip_axes if abs(v.co[a]) < CLIP_EPS]
        p = project(p)
        for a in on_center:  # mirror merkez çizgisinden ayrılmasın
            p[a] = 0.0
        v.co = p
    return len(updates)


def screen_weights(bm, ob, region, rv3d, mouse, radius, front_only):
    """Fırça dairesine düşen vertex'ler ve yumuşak falloff ağırlıkları."""
    n = len(bm.verts)
    if n == 0:
        return {}
    bm.verts.ensure_lookup_table()
    co = np.array([v.co[:] for v in bm.verts], dtype=np.float64)
    m = np.array(rv3d.perspective_matrix @ ob.matrix_world)
    h = np.c_[co, np.ones(n)] @ m.T
    w = h[:, 3]
    ok = w > 1e-6
    w = np.where(ok, w, 1.0)
    sx = (h[:, 0] / w * 0.5 + 0.5) * region.width
    sy = (h[:, 1] / w * 0.5 + 0.5) * region.height
    d = np.hypot(sx - mouse[0], sy - mouse[1])
    idx = np.nonzero(ok & (d < radius))[0]
    if not len(idx):
        return {}

    t = 1.0 - d[idx] / radius
    fall = t * t * (3.0 - 2.0 * t)  # smoothstep

    mw = ob.matrix_world
    nmat = mw.to_3x3().inverted_safe().transposed()
    view_inv = rv3d.view_matrix.inverted()
    eye = view_inv.translation
    view_dir = -(view_inv.to_3x3() @ Vector((0, 0, 1)))

    out = {}
    for i, f in zip(idx.tolist(), fall.tolist()):
        if front_only:
            v = bm.verts[i]
            vd = (mw @ v.co - eye) if rv3d.is_perspective else view_dir
            if (nmat @ v.normal).dot(vd) > 0:
                continue
        out[i] = f
    return out


# ---------------------------------------------------------------- modal fırça

def _circle(cx, cy, r, seg=48):
    return [(cx + r * math.cos(a), cy + r * math.sin(a))
            for a in (2 * math.pi * k / seg for k in range(seg))]


class TOOLKIT_OT_relax_brush(bpy.types.Operator):
    """Fırçayla retopo vertex'lerini gevşetir ve hedef yüzeye yapıştırır.
    Sol tık: uygula | Ctrl+Tekerlek veya [ ]: yarıçap | Shift+Tekerlek: güç | Esc/Sağ tık: çık"""

    bl_idname = "toolkit.relax_brush"
    bl_label = "Relax Fırçası"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH" and context.area and context.area.type == "VIEW_3D"

    # -- yardımcılar
    def _region(self, context):
        return next((r for r in context.area.regions if r.type == "WINDOW"), None)

    def _inside(self):
        x, y = self.mouse
        return 0 <= x < self.region.width and 0 <= y < self.region.height

    def _header(self, context):
        s = context.scene.toolkit_retopo
        context.area.header_text_set(
            f"Relax  |  Yarıçap {s.radius}px  Güç {s.strength:.2f}  |  "
            "Sol tık: uygula   Ctrl+Tekerlek / [ ]: yarıçap   Shift+Tekerlek: güç   Esc / Sağ tık: çık")

    def _draw(self):
        if not self._inside():
            return
        s = bpy.context.scene.toolkit_retopo
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        gpu.state.blend_set("ALPHA")
        gpu.state.line_width_set(1.5)
        for r, col in ((s.radius, (1, 1, 1, 0.9)), (s.radius * s.strength, (0.3, 0.8, 1, 0.6))):
            batch = batch_for_shader(shader, "LINE_LOOP", {"pos": _circle(*self.mouse, r)})
            shader.uniform_float("color", col)
            batch.draw(shader)
        gpu.state.line_width_set(1.0)
        gpu.state.blend_set("NONE")

    def _stroke_step(self, context):
        s = context.scene.toolkit_retopo
        # her adımda yeniden al: fırça açıkken Ctrl+Z yapılırsa eski referans geçersizdir
        self.bm = bmesh.from_edit_mesh(self.ob.data)
        weights = screen_weights(self.bm, self.ob, self.region, self.rv3d,
                                 self.mouse, s.radius, s.front_only)
        if weights:
            relax_verts(self.bm, weights, s.strength, s.pin_boundary, self.project, self.clip)
            bmesh.update_edit_mesh(self.ob.data, loop_triangles=False, destructive=False)

    def _finish(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._handle, "WINDOW")
        context.window_manager.event_timer_remove(self._timer)
        context.area.header_text_set(None)
        context.area.tag_redraw()

    # -- akış
    def invoke(self, context, event):
        self.region = self._region(context)
        self.rv3d = context.area.spaces.active.region_3d
        if self.region is None or self.rv3d is None:
            return {"CANCELLED"}
        self.ob = context.edit_object
        self.bm = bmesh.from_edit_mesh(self.ob.data)
        s = context.scene.toolkit_retopo
        self.project = SurfaceProjector(self.ob, self.bm, s.target, context.evaluated_depsgraph_get())
        self.clip = mirror_clip_axes(self.ob)
        self.mouse = (event.mouse_x - self.region.x, event.mouse_y - self.region.y)
        self.stroking = False

        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), "WINDOW", "POST_PIXEL")
        self._timer = context.window_manager.event_timer_add(1 / 30, window=context.window)
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        s = context.scene.toolkit_retopo
        if context.mode != "EDIT_MESH" or context.edit_object != self.ob:
            self._finish(context)
            return {"CANCELLED"}
        self.mouse = (event.mouse_x - self.region.x, event.mouse_y - self.region.y)
        context.area.tag_redraw()

        if event.type == "TIMER":
            if self.stroking:
                self._stroke_step(context)
            return {"RUNNING_MODAL"}

        if event.type == "MOUSEMOVE":
            if self.stroking:
                self._stroke_step(context)
            return {"PASS_THROUGH"}

        if event.type in {"ESC", "RIGHTMOUSE", "RET"} and event.value == "PRESS" and not self.stroking:
            self._finish(context)
            return {"FINISHED"}

        if event.type == "LEFTMOUSE":
            if event.value == "PRESS" and self._inside():
                self.stroking = True
                self._stroke_step(context)
                return {"RUNNING_MODAL"}
            if event.value == "RELEASE" and self.stroking:
                self.stroking = False
                bpy.ops.ed.undo_push(message="Relax")
                return {"RUNNING_MODAL"}

        if event.value == "PRESS":
            up = event.type in {"WHEELUPMOUSE", "RIGHT_BRACKET"}
            down = event.type in {"WHEELDOWNMOUSE", "LEFT_BRACKET"}
            is_bracket = event.type in {"LEFT_BRACKET", "RIGHT_BRACKET"}
            if (up or down) and event.shift:
                s.strength = min(1.0, max(0.01, s.strength + (0.05 if up else -0.05)))
                self._header(context)
                return {"RUNNING_MODAL"}
            if (up or down) and (event.ctrl or is_bracket):
                s.radius = max(5, int(s.radius * (1.1 if up else 1 / 1.1)))
                self._header(context)
                return {"RUNNING_MODAL"}

        return {"PASS_THROUGH"}  # orbit / zoom / pan serbest


# ---------------------------------------------------------------- panel

class TOOLKIT_PT_retopo(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_retopo"
    bl_label = "Retopo"
    bl_icon_name = "MOD_SHRINKWRAP"

    def draw(self, context):
        layout = self.layout
        s = context.scene.toolkit_retopo
        layout.prop(s, "target", icon="MESH_MONKEY")
        col = layout.column(align=True)
        col.prop(s, "radius")
        col.prop(s, "strength", slider=True)
        layout.prop(s, "pin_boundary")
        layout.prop(s, "front_only")
        col = layout.column()
        col.scale_y = 1.4
        col.operator(TOOLKIT_OT_relax_brush.bl_idname, icon="BRUSH_DATA")
        if context.mode != "EDIT_MESH":
            layout.label(text="Edit Mode'da kullanılır", icon="INFO")


classes = (
    ToolkitRetopoSettings,
    TOOLKIT_OT_relax_brush,
    TOOLKIT_PT_retopo,
)


def register_extra():
    bpy.types.Scene.toolkit_retopo = bpy.props.PointerProperty(type=ToolkitRetopoSettings)


def unregister_extra():
    del bpy.types.Scene.toolkit_retopo
