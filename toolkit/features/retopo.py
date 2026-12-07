"""Başlık: Retopo

- Retopo Modu: snapping + Shrinkwrap + görünüm ayarlarını tek tıkla aç/kapat
- Fırça (Alt+R Relax, Alt+T Tweak): vertex'leri gevşetir / sürükler, hedef yüzeye yapıştırır
- Seçimi Yüzeye Yapıştır, Loop'u Eşit Aralıkla
"""

import math
from collections import defaultdict

import bmesh
import bpy
import gpu
import numpy as np
from bpy_extras.view3d_utils import region_2d_to_location_3d
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from ..core import SubPanel

CLIP_EPS = 1e-4          # mirror clipping: merkez çizgisinde sayılacak mesafe
RETOPO_MOD = "TK Retopo Shrinkwrap"
PREV_KEY = "toolkit_retopo_prev"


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
        description="Kapalı: açık kenardaki vertex'ler kenar boyunca kayar (Relax)")
    front_only: bpy.props.BoolProperty(
        name="Sadece Önden Görünen", default=True,
        description="Arka yüze bakan vertex'leri etkileme")
    offset: bpy.props.FloatProperty(
        name="Yüzey Mesafesi", default=0.002, min=0.0, soft_max=0.05, subtype="DISTANCE",
        precision=4, description="Retopo Modu'nda Shrinkwrap'in yüzeyden uzaklığı")


# ================================================================ çekirdek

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


def set_co(v, p, project, clip_axes):
    """Yeni konumu yüzeye yapıştırıp yazar; mirror merkezindekiler merkezde kalır."""
    on_center = [a for a in clip_axes if abs(v.co[a]) < CLIP_EPS]
    p = project(p) if project else p
    for a in on_center:
        p[a] = 0.0
    v.co = p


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
        set_co(v, p, project, clip_axes)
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
        v = bm.verts[i]
        if v.hide:
            continue
        if front_only:
            vd = (mw @ v.co - eye) if rv3d.is_perspective else view_dir
            if (nmat @ v.normal).dot(vd) > 0:
                continue
        out[i] = f
    return out


def edge_chains(bm):
    """Seçili kenarlardan zincirler: [(vertex listesi, kapalı mı)]. Dallanan seçimler atlanır."""
    adj = defaultdict(list)
    for e in bm.edges:
        if e.select and not e.hide:
            a, b = e.verts
            adj[a].append(b)
            adj[b].append(a)
    seen, chains, skipped = set(), [], 0
    for start in list(adj):
        if start in seen:
            continue
        comp, stack = set(), [start]
        while stack:
            v = stack.pop()
            if v in comp:
                continue
            comp.add(v)
            stack.extend(adj[v])
        seen |= comp
        if any(len(adj[v]) > 2 for v in comp) or len(comp) < 3:
            skipped += 1
            continue
        ends = [v for v in comp if len(adj[v]) == 1]
        closed = not ends
        cur = ends[0] if ends else next(iter(comp))
        order, prev = [cur], None
        while True:
            nxt = [o for o in adj[cur] if o is not prev and o not in order]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            order.append(cur)
        chains.append((order, closed))
    return chains, skipped


def equalize_chain(verts, closed):
    """Zinciri kendi poligon çizgisi üzerinde eşit aralıkla yeniden dağıtır."""
    pts = [v.co.copy() for v in verts]
    path = pts + [pts[0]] if closed else pts
    seg = [(path[i + 1] - path[i]).length for i in range(len(path) - 1)]
    total = sum(seg)
    if total < 1e-12:
        return []
    count = len(pts) if closed else len(pts) - 1
    step = total / count
    out, j, acc = [], 0, 0.0
    targets = range(1, len(pts)) if closed else range(1, len(pts) - 1)
    for k in targets:
        dist = k * step
        while j < len(seg) - 1 and acc + seg[j] < dist:
            acc += seg[j]
            j += 1
        t = 0.0 if seg[j] < 1e-12 else (dist - acc) / seg[j]
        out.append((verts[k], path[j].lerp(path[j + 1], min(max(t, 0.0), 1.0))))
    return out


# ================================================================ modal fırça

def _circle(cx, cy, r, seg=48):
    return [(cx + r * math.cos(a), cy + r * math.sin(a))
            for a in (2 * math.pi * k / seg for k in range(seg))]


class TOOLKIT_OT_relax_brush(bpy.types.Operator):
    """Retopo fırçası. Relax: aralıkları gevşetir. Tweak: vertex'leri sürükler.
    İkisi de hedef yüzeye yapıştırır. Sol tık: uygula | Ctrl+Tekerlek veya [ ]: yarıçap |
    Shift+Tekerlek: güç | Tab: mod değiştir | Esc/Sağ tık: çık"""

    bl_idname = "toolkit.relax_brush"
    bl_label = "Retopo Fırçası"
    bl_options = {"REGISTER"}

    mode: bpy.props.EnumProperty(items=(
        ("RELAX", "Relax", "Aralıkları gevşet"),
        ("TWEAK", "Tweak", "Vertex'leri sürükle"),
    ))

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH" and context.area and context.area.type == "VIEW_3D"

    # -- yardımcılar
    def _inside(self):
        x, y = self.mouse
        return 0 <= x < self.region.width and 0 <= y < self.region.height

    def _header(self, context):
        s = context.scene.toolkit_retopo
        name = "Relax" if self.mode == "RELAX" else "Tweak"
        power = f"  Güç {s.strength:.2f}" if self.mode == "RELAX" else ""
        context.area.header_text_set(
            f"{name}  |  Yarıçap {s.radius}px{power}  |  Sol tık: uygula   "
            "Ctrl+Tekerlek / [ ]: yarıçap   Shift+Tekerlek: güç   Tab: Relax/Tweak   Esc / Sağ tık: çık")

    def _draw(self):
        if not self._inside():
            return
        s = bpy.context.scene.toolkit_retopo
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        gpu.state.blend_set("ALPHA")
        gpu.state.line_width_set(1.5)
        outer = (1, 1, 1, 0.9) if self.mode == "RELAX" else (1, 0.7, 0.2, 0.9)
        rings = [(s.radius, outer)]
        if self.mode == "RELAX":
            rings.append((s.radius * s.strength, (0.3, 0.8, 1, 0.6)))
        for r, col in rings:
            batch = batch_for_shader(shader, "LINE_LOOP", {"pos": _circle(*self.mouse, r)})
            shader.uniform_float("color", col)
            batch.draw(shader)
        gpu.state.line_width_set(1.0)
        gpu.state.blend_set("NONE")

    def _refresh_bm(self):
        # her adımda yeniden al: fırça açıkken Ctrl+Z yapılırsa eski referans geçersizdir
        self.bm = bmesh.from_edit_mesh(self.ob.data)
        self.bm.verts.ensure_lookup_table()

    def _commit(self):
        bmesh.update_edit_mesh(self.ob.data, loop_triangles=False, destructive=False)

    def _relax_step(self, context):
        s = context.scene.toolkit_retopo
        self._refresh_bm()
        weights = screen_weights(self.bm, self.ob, self.region, self.rv3d,
                                 self.mouse, s.radius, s.front_only)
        if weights:
            relax_verts(self.bm, weights, s.strength, s.pin_boundary, self.project, self.clip)
            self._commit()

    def _tweak_begin(self, context):
        s = context.scene.toolkit_retopo
        self._refresh_bm()
        self.grab = screen_weights(self.bm, self.ob, self.region, self.rv3d,
                                   self.mouse, s.radius, s.front_only)
        if not self.grab:
            return
        mw = self.ob.matrix_world
        tot = sum(self.grab.values())
        self.grab_depth = sum((mw @ self.bm.verts[i].co * w for i, w in self.grab.items()),
                              Vector()) / tot
        self.last_mouse = self.mouse

    def _tweak_step(self, context):
        if not getattr(self, "grab", None) or self.mouse == self.last_mouse:
            return
        self._refresh_bm()
        p0 = region_2d_to_location_3d(self.region, self.rv3d, self.last_mouse, self.grab_depth)
        p1 = region_2d_to_location_3d(self.region, self.rv3d, self.mouse, self.grab_depth)
        d = self.ob.matrix_world.inverted_safe().to_3x3() @ (p1 - p0)
        for i, w in self.grab.items():
            if i < len(self.bm.verts):
                v = self.bm.verts[i]
                set_co(v, v.co + d * w, self.project, self.clip)
        self._commit()
        self.grab_depth += (p1 - p0)
        self.last_mouse = self.mouse

    def _finish(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._handle, "WINDOW")
        context.window_manager.event_timer_remove(self._timer)
        context.area.header_text_set(None)
        context.area.tag_redraw()

    # -- akış
    def invoke(self, context, event):
        self.region = next((r for r in context.area.regions if r.type == "WINDOW"), None)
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
        self.grab = None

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
            if self.stroking and self.mode == "RELAX":
                self._relax_step(context)
            return {"RUNNING_MODAL"}

        if event.type == "MOUSEMOVE":
            if self.stroking:
                if self.mode == "RELAX":
                    self._relax_step(context)
                else:
                    self._tweak_step(context)
            return {"PASS_THROUGH"}

        if event.type in {"ESC", "RIGHTMOUSE", "RET"} and event.value == "PRESS" and not self.stroking:
            self._finish(context)
            return {"FINISHED"}

        if event.type == "TAB" and event.value == "PRESS" and not self.stroking:
            self.mode = "TWEAK" if self.mode == "RELAX" else "RELAX"
            self._header(context)
            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE":
            if event.value == "PRESS" and self._inside():
                self.stroking = True
                if self.mode == "RELAX":
                    self._relax_step(context)
                else:
                    self._tweak_begin(context)
                return {"RUNNING_MODAL"}
            if event.value == "RELEASE" and self.stroking:
                self.stroking = False
                self.grab = None
                bpy.ops.ed.undo_push(message="Relax" if self.mode == "RELAX" else "Tweak")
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


# ================================================================ tek seferlik araçlar

class TOOLKIT_OT_project_selection(bpy.types.Operator):
    """Seçili vertex'leri hedef yüzeye yapıştırır"""

    bl_idname = "toolkit.project_selection"
    bl_label = "Seçimi Yüzeye Yapıştır"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def execute(self, context):
        s = context.scene.toolkit_retopo
        if s.target is None or s.target == context.edit_object:
            self.report({"ERROR"}, "Önce Hedef Yüzey seç")
            return {"CANCELLED"}
        done = 0
        dg = context.evaluated_depsgraph_get()
        for ob in context.objects_in_mode_unique_data:
            bm = bmesh.from_edit_mesh(ob.data)
            proj = SurfaceProjector(ob, bm, s.target, dg)
            clip = mirror_clip_axes(ob)
            for v in bm.verts:
                if v.select and not v.hide:
                    set_co(v, v.co.copy(), proj, clip)
                    done += 1
            bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
        self.report({"INFO"}, f"{done} vertex yüzeye yapıştırıldı")
        return {"FINISHED"}


class TOOLKIT_OT_equalize_loops(bpy.types.Operator):
    """Seçili edge loop / zincirlerdeki vertex'leri eşit aralıkla dizer.
    Açık zincirde uçlar sabit kalır. Hedef yüzey seçiliyse ona yapıştırır"""

    bl_idname = "toolkit.equalize_loops"
    bl_label = "Loop'u Eşit Aralıkla"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def execute(self, context):
        s = context.scene.toolkit_retopo
        dg = context.evaluated_depsgraph_get()
        n_chains = n_skipped = 0
        for ob in context.objects_in_mode_unique_data:
            bm = bmesh.from_edit_mesh(ob.data)
            has_target = s.target is not None and s.target != ob
            proj = SurfaceProjector(ob, bm, s.target, dg) if has_target else None
            clip = mirror_clip_axes(ob)
            chains, skipped = edge_chains(bm)
            n_skipped += skipped
            for verts, closed in chains:
                for v, p in equalize_chain(verts, closed):
                    set_co(v, p, proj, clip)
                n_chains += 1
            bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
        if not n_chains:
            self.report({"WARNING"}, "Seçili edge loop / zincir yok (dallanan seçimler atlanır)")
            return {"CANCELLED"}
        msg = f"{n_chains} zincir eşitlendi"
        if n_skipped:
            msg += f", {n_skipped} dallanan seçim atlandı"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class TOOLKIT_OT_retopo_mode(bpy.types.Operator):
    """Retopo için snapping (Face Project), Shrinkwrap ve görünüm ayarlarını açar / eski haline döndürür"""

    bl_idname = "toolkit.retopo_mode"
    bl_label = "Retopo Modu"
    bl_options = {"REGISTER", "UNDO"}

    enable: bpy.props.BoolProperty()

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return ob is not None and ob.type == "MESH"

    def execute(self, context):
        ob = context.active_object
        s = context.scene.toolkit_retopo
        ts = context.scene.tool_settings
        scene = context.scene

        if self.enable:
            if s.target is None or s.target == ob:
                self.report({"ERROR"}, "Önce Hedef Yüzey seç (retopo mesh'inden farklı bir obje)")
                return {"CANCELLED"}
            if PREV_KEY not in scene:
                scene[PREV_KEY] = {
                    "use_snap": ts.use_snap,
                    "snap_elements": list(ts.snap_elements),
                    "use_snap_self": ts.use_snap_self,
                    "in_front": ob.show_in_front,
                    "show_wire": ob.show_wire,
                    "target_hide_select": s.target.hide_select,
                    "target": s.target.name,
                }
            ts.use_snap = True
            ts.snap_elements = {"FACE_PROJECT"}
            ts.use_snap_self = False
            ob.show_in_front = True
            ob.show_wire = True
            s.target.hide_select = True  # yanlışlıkla high-poly'yi seçmeyi engeller

            mod = ob.modifiers.get(RETOPO_MOD) or ob.modifiers.new(RETOPO_MOD, "SHRINKWRAP")
            mod.target = s.target
            mod.wrap_method = "NEAREST_SURFACEPOINT"
            mod.wrap_mode = "ABOVE_SURFACE"
            mod.offset = s.offset
            mod.show_in_editmode = True
            mod.show_on_cage = True
            self.report({"INFO"}, "Retopo Modu açık")
        else:
            prev = scene.get(PREV_KEY)
            if prev:
                ts.use_snap = prev["use_snap"]
                ts.snap_elements = set(prev["snap_elements"]) or {"INCREMENT"}
                ts.use_snap_self = prev["use_snap_self"]
                ob.show_in_front = prev["in_front"]
                ob.show_wire = prev["show_wire"]
                tgt = bpy.data.objects.get(prev["target"])
                if tgt:
                    tgt.hide_select = prev["target_hide_select"]
                del scene[PREV_KEY]
            mod = ob.modifiers.get(RETOPO_MOD)
            if mod:
                ob.modifiers.remove(mod)
            self.report({"INFO"}, "Retopo Modu kapalı, ayarlar geri alındı")
        return {"FINISHED"}


# ================================================================ panel

class TOOLKIT_PT_retopo(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_retopo"
    bl_label = "Retopo"
    bl_icon_name = "MOD_SHRINKWRAP"

    def draw(self, context):
        layout = self.layout
        s = context.scene.toolkit_retopo
        ob = context.active_object
        layout.prop(s, "target", icon="MESH_MONKEY")

        active = ob is not None and ob.type == "MESH" and RETOPO_MOD in ob.modifiers
        row = layout.row(align=True)
        row.operator(TOOLKIT_OT_retopo_mode.bl_idname,
                     text="Retopo Modunu Kapat" if active else "Retopo Modunu Aç",
                     icon="CANCEL" if active else "SNAP_FACE",
                     depress=active).enable = not active
        layout.prop(s, "offset")

        box = layout.box()
        box.label(text="Fırça", icon="BRUSH_DATA")
        col = box.column(align=True)
        col.prop(s, "radius")
        col.prop(s, "strength", slider=True)
        box.prop(s, "pin_boundary")
        box.prop(s, "front_only")
        row = box.row(align=True)
        row.scale_y = 1.3
        row.operator(TOOLKIT_OT_relax_brush.bl_idname, text="Relax  (Alt+R)").mode = "RELAX"
        row.operator(TOOLKIT_OT_relax_brush.bl_idname, text="Tweak  (Alt+T)").mode = "TWEAK"

        col = layout.column(align=True)
        col.operator(TOOLKIT_OT_project_selection.bl_idname, icon="SNAP_ON")
        col.operator(TOOLKIT_OT_equalize_loops.bl_idname, icon="IPO_LINEAR")
        if context.mode != "EDIT_MESH":
            layout.label(text="Fırça ve araçlar Edit Mode'da çalışır", icon="INFO")


classes = (
    ToolkitRetopoSettings,
    TOOLKIT_OT_relax_brush,
    TOOLKIT_OT_project_selection,
    TOOLKIT_OT_equalize_loops,
    TOOLKIT_OT_retopo_mode,
    TOOLKIT_PT_retopo,
)

_keymaps = []


def register_extra():
    bpy.types.Scene.toolkit_retopo = bpy.props.PointerProperty(type=ToolkitRetopoSettings)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="Mesh", space_type="EMPTY")
        for key, mode in (("R", "RELAX"), ("T", "TWEAK")):
            kmi = km.keymap_items.new(TOOLKIT_OT_relax_brush.bl_idname, key, "PRESS", alt=True)
            kmi.properties.mode = mode
            _keymaps.append((km, kmi))


def unregister_extra():
    for km, kmi in _keymaps:
        km.keymap_items.remove(kmi)
    _keymaps.clear()
    del bpy.types.Scene.toolkit_retopo
