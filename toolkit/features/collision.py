"""Başlık: Collision

Collision mesh'leri objenin child'ı olarak oluşturulur; Export panelinde
"Child'ları Dahil Et" açıkken aynı FBX'e girerler.

Unreal adlandırması (FBX import'ta otomatik tanınır):
    UBX_<Ad>_01  kutu     USP_<Ad>_01  küre     UCX_<Ad>_01  convex
    <Ad>_Complex_01  low-poly mesh (Unreal export'unda ana FBX'e girmez; ayrı
                     export edilip Static Mesh > Complex Collision Mesh olarak atanır)
Unity adlandırması: <Ad>_Collider_01 (Unity'de Mesh Collider olarak bağlanır)
"""

import re

import bmesh
import bpy
import numpy as np
from mathutils import Vector

from ..core import SubPanel

PREFIX = {"BOX": "UBX_", "SPHERE": "USP_", "CONVEX": "UCX_", "PARTS": "UCX_"}
COLLISION_RE = re.compile(r"^(UBX|USP|UCX|UCP)_|_Collider_\d+$|_Complex_\d+$")
COMPLEX_RE = re.compile(r"_Complex_\d+$")

NAMING_ITEMS = (
    ("UNREAL", "Unreal", "UBX_ / USP_ / UCX_ ön ekleri, mesh için _Complex"),
    ("UNITY", "Unity", "<Ad>_Collider_01"),
)
SHAPE_ITEMS = (
    ("BOX", "Kutu", "Hizalı bounding box", "MESH_CUBE", 0),
    ("SPHERE", "Küre", "Kuşatan küre", "MESH_UVSPHERE", 1),
    ("CONVEX", "Convex", "Convex hull (vertex sınırlı)", "MESH_ICOSPHERE", 2),
    ("PARTS", "Parçalar", "Mesh'i parçalara ayırıp her parçaya ayrı convex hull "
     "(Unreal: UCX_Ad_01, _02...)", "MOD_EXPLODE", 4),
    ("MESH", "Mesh", "Aynı mesh'in low-poly kopyası (convex değil)", "MOD_DECIM", 3),
)
SPLIT_ITEMS = (
    ("LOOSE", "Kopuk Parçalar", "Birbirine bağlı olmayan her parça ayrı collision"),
    ("MATERIAL", "Material", "Her material bölgesi ayrı collision"),
)


def _props(cls_name):
    return {
        "naming": bpy.props.EnumProperty(name="Adlandırma", items=NAMING_ITEMS),
        "shape": bpy.props.EnumProperty(name="Şekil", items=SHAPE_ITEMS, default="CONVEX"),
        "max_verts": bpy.props.IntProperty(
            name="Max Vertex", default=32, min=4, max=255,
            description="Convex hull en fazla bu kadar vertex'ten oluşur"),
        "split_by": bpy.props.EnumProperty(name="Ayır", items=SPLIT_ITEMS),
        "ratio": bpy.props.FloatProperty(
            name="Oran", default=0.2, min=0.01, max=1.0, subtype="FACTOR",
            description="Mesh collision: orijinal üçgen sayısının bu oranı kadar"),
    }


ToolkitCollisionSettings = type("ToolkitCollisionSettings", (bpy.types.PropertyGroup,),
                                {"__annotations__": _props("settings")})


def collision_name(base, naming, shape, existing):
    for i in range(1, 100):
        if naming == "UNITY":
            n = f"{base}_Collider_{i:02d}"
        elif shape == "MESH":
            n = f"{base}_Complex_{i:02d}"
        else:
            n = f"{PREFIX[shape]}{base}_{i:02d}"
        if n not in existing:
            return n
    return f"{base}_Collision"


# ---------------------------------------------------------------- şekiller

def _bounds(pts):
    a = np.array([p[:] for p in pts])
    return Vector(a.min(axis=0)), Vector(a.max(axis=0))


def _box(bm, pts):
    lo, hi = _bounds(pts)
    for i in range(3):  # düz objede sıfır kalınlık olmasın
        if hi[i] - lo[i] < 1e-4:
            lo[i] -= 0.005
            hi[i] += 0.005
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector(lo[i] + (v.co[i] + 0.5) * (hi[i] - lo[i]) for i in range(3))


def _sphere(bm, pts):
    lo, hi = _bounds(pts)
    c = (lo + hi) / 2
    r = max((p - c).length for p in pts) or 0.01
    bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=r)
    bmesh.ops.translate(bm, verts=bm.verts, vec=c)


def _hull_bm(pts):
    bm = bmesh.new()
    vs = [bm.verts.new(p) for p in pts]
    res = bmesh.ops.convex_hull(bm, input=vs)
    junk = set(res["geom_interior"]) | set(res["geom_unused"])
    bmesh.ops.delete(bm, geom=[g for g in junk if isinstance(g, bmesh.types.BMVert)],
                     context="VERTS")
    return bm


def _farthest_points(P, k):
    """Farthest point sampling: eksenlerdeki uç noktalardan başlar, her adımda
    seçilenlere en uzak noktayı ekler. Şekli en iyi kapsayan k noktayı verir."""
    seeds = {int(i) for ax in range(3) for i in (P[:, ax].argmin(), P[:, ax].argmax())}
    chosen = list(seeds)[:k]
    d = np.min(np.linalg.norm(P[:, None, :] - P[chosen][None, :, :], axis=2), axis=1)
    while len(chosen) < k:
        i = int(d.argmax())
        if d[i] <= 0:
            break
        chosen.append(i)
        d = np.minimum(d, np.linalg.norm(P - P[i], axis=1))
    return chosen


def convex_bm(pts, max_verts):
    """Convex hull; vertex sayısı max_verts'i aşarsa uç noktalardan seçilen
    alt kümenin hull'ı alınır (sonuç her zaman sınırın içinde kalır)."""
    bm = _hull_bm(pts)
    if len(bm.verts) <= max_verts:
        return bm
    P = np.array([v.co[:] for v in bm.verts])
    bm.free()
    k, best = max_verts, None
    for _ in range(6):  # seçilenlerin bir kısmı hull içinde kalabilir: sınıra kadar doldur
        cand = _hull_bm([Vector(P[i]) for i in _farthest_points(P, min(k, len(P)))])
        n = len(cand.verts)
        if n <= max_verts:
            if best is not None:
                best.free()
            best = cand
            if n == max_verts or k >= len(P):
                break
            k += max_verts - n
        else:
            cand.free()
            break
    return best


def lowpoly_mesh(context, ob, ratio, name):
    """Objenin (modifier'lar dahil) low-poly kopyası; Edit Mode'da sadece seçili yüzler."""
    if ob.mode == "EDIT":
        src = bmesh.from_edit_mesh(ob.data).copy()
        bmesh.ops.delete(src, geom=[f for f in src.faces if not f.select or f.hide],
                         context="FACES_ONLY")
        bmesh.ops.delete(src, geom=[v for v in src.verts if not v.link_faces], context="VERTS")
        if not src.faces:
            src.free()
            return None
        me = bpy.data.meshes.new(name)
        src.to_mesh(me)
        src.free()
    else:
        dg = context.evaluated_depsgraph_get()
        me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
        me.name = name
    me.materials.clear()
    while me.uv_layers:
        me.uv_layers.remove(me.uv_layers[0])

    if ratio < 1.0:
        tmp = bpy.data.objects.new("__tk_tmp", me)
        context.scene.collection.objects.link(tmp)
        dec = tmp.modifiers.new("d", "DECIMATE")
        dec.ratio = ratio
        dg = context.evaluated_depsgraph_get()
        reduced = bpy.data.meshes.new_from_object(tmp.evaluated_get(dg))
        bpy.data.objects.remove(tmp)
        bpy.data.meshes.remove(me)
        me = reduced
        me.name = name
    return me


def part_groups(context, ob, split_by):
    """Parçaların nokta listeleri (obje local). Edit Mode'da sadece seçili yüzler."""
    if ob.mode == "EDIT":
        bm = bmesh.from_edit_mesh(ob.data)
        faces = [f for f in bm.faces if f.select and not f.hide]
        coords = {v.index: v.co.copy() for f in faces for v in f.verts}
        polys = [([v.index for v in f.verts], f.material_index) for f in faces]
    else:
        dg = context.evaluated_depsgraph_get()
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        coords = {v.index: v.co.copy() for v in me.vertices}
        polys = [(list(p.vertices), p.material_index) for p in me.polygons]
        ev.to_mesh_clear()

    if split_by == "MATERIAL":
        groups = {}
        for vs, mi in polys:
            groups.setdefault(mi, set()).update(vs)
        sets = [groups[k] for k in sorted(groups)]
    else:  # LOOSE: yüzler üzerinden bağlı bileşenler (union-find)
        parent = {}

        def find(a):
            while parent.setdefault(a, a) != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for vs, _ in polys:
            r = find(vs[0])
            for v in vs[1:]:
                rv = find(v)
                if rv != r:
                    parent[rv] = r
        comps = {}
        for vs, _ in polys:
            for v in vs:
                comps.setdefault(find(v), set()).add(v)
        sets = list(comps.values())
    return [[coords[i] for i in s] for s in sets]


def _is_flat(pts):
    a = np.array([p[:] for p in pts])
    a = a - a.mean(axis=0)
    return np.linalg.svd(a, compute_uv=False)[-1] < 1e-5 * max(1.0, np.abs(a).max())


def source_points(context, ob):
    """Edit Mode'da seçili vertex'ler, değilse modifier'lar dahil tüm vertex'ler (obje local)."""
    if ob.mode == "EDIT":
        bm = bmesh.from_edit_mesh(ob.data)
        return [v.co.copy() for v in bm.verts if v.select and not v.hide]
    dg = context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    pts = [v.co.copy() for v in me.vertices]
    ev.to_mesh_clear()
    return pts


# ---------------------------------------------------------------- operatörler

class TOOLKIT_OT_make_collision(bpy.types.Operator):
    """Seçili objeler için collision mesh oluşturur (Edit Mode'da: seçimden).
    Oluşturduktan sonra sol alttaki panelden şekil / Max Vertex / Oran değiştirilebilir"""

    bl_idname = "toolkit.make_collision"
    bl_label = "Collision Oluştur"
    bl_options = {"REGISTER", "UNDO"}
    __annotations__ = _props("op")

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"} and any(
            o.type == "MESH" for o in context.selected_objects)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "naming", expand=True)
        layout.prop(self, "shape", expand=True)
        if self.shape == "PARTS":
            layout.prop(self, "split_by", expand=True)
        if self.shape in {"CONVEX", "PARTS"}:
            layout.prop(self, "max_verts")
        elif self.shape == "MESH":
            layout.prop(self, "ratio", slider=True)

    def execute(self, context):
        # panelden / script'ten çağrılınca sahne ayarlarını al; redo panelinde
        # değiştirilen değerler ise olduğu gibi kullanılır
        s = context.scene.toolkit_collision
        for p in ("naming", "shape", "max_verts", "split_by", "ratio"):
            if not self.properties.is_property_set(p):
                setattr(self, p, getattr(s, p))
            else:
                setattr(s, p, getattr(self, p))

        if context.mode == "EDIT_MESH":
            targets = list(context.objects_in_mode_unique_data)
        else:
            targets = [o for o in context.selected_objects
                       if o.type == "MESH" and not COLLISION_RE.search(o.name)]
        existing = set(bpy.data.objects.keys())
        made = []

        def add(ob, name, me):
            existing.add(name)
            col = bpy.data.objects.new(name, me)
            for c in ob.users_collection:
                c.objects.link(col)
            col.parent = ob                 # obje local uzayında, onunla hareket eder
            col.display_type = "WIRE"
            col.hide_render = True
            made.append(col)

        def from_bm(name, bm):
            me = bpy.data.meshes.new(name)
            bm.to_mesh(me)
            bm.free()
            return me

        for ob in targets:
            if self.shape == "MESH":
                name = collision_name(ob.name, self.naming, self.shape, existing)
                me = lowpoly_mesh(context, ob, self.ratio, name)
                if me is not None:
                    add(ob, name, me)
                continue

            if self.shape == "PARTS":
                for pts in part_groups(context, ob, self.split_by):
                    if len(pts) < 3:
                        continue
                    name = collision_name(ob.name, self.naming, self.shape, existing)
                    if len(pts) < 4 or _is_flat(pts):
                        bm = bmesh.new()
                        _box(bm, pts)       # düz parça: ince kutu (yine convex)
                    else:
                        bm = convex_bm(pts, self.max_verts)
                    add(ob, name, from_bm(name, bm))
                continue

            pts = source_points(context, ob)
            if len(pts) < (4 if self.shape == "CONVEX" else 1):
                continue
            name = collision_name(ob.name, self.naming, self.shape, existing)
            if self.shape == "CONVEX":
                bm = convex_bm(pts, self.max_verts)
            else:
                bm = bmesh.new()
                (_box if self.shape == "BOX" else _sphere)(bm, pts)
            add(ob, name, from_bm(name, bm))

        if not made:
            self.report({"WARNING"}, "Collision oluşturulamadı (convex için en az 4 vertex, "
                                     "Edit Mode'da mesh/parçalar için seçili yüz gerekir)")
            return {"CANCELLED"}
        info = ", ".join(f"{o.name} ({len(o.data.vertices)} v)" for o in made[:3])
        self.report({"INFO"}, f"{len(made)} collision: {info}" + ("…" if len(made) > 3 else ""))
        return {"FINISHED"}


class TOOLKIT_OT_remove_collision(bpy.types.Operator):
    """Seçili objelerin child'ı olan collision mesh'lerini siler"""

    bl_idname = "toolkit.remove_collision"
    bl_label = "Collision'ları Sil"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(context.selected_objects)

    def execute(self, context):
        victims = {c for o in context.selected_objects for c in o.children
                   if COLLISION_RE.search(c.name)}
        victims |= {o for o in context.selected_objects if COLLISION_RE.search(o.name)}
        n = len(victims)
        for o in victims:
            me = o.data
            bpy.data.objects.remove(o)
            if me and me.users == 0:
                bpy.data.meshes.remove(me)
        self.report({"INFO"}, f"{n} collision silindi")
        return {"FINISHED"}


class TOOLKIT_PT_collision(SubPanel, bpy.types.Panel):
    bl_idname = "TOOLKIT_PT_collision"
    bl_label = "Collision"
    bl_icon_name = "MOD_PHYSICS"

    def draw(self, context):
        layout = self.layout
        s = context.scene.toolkit_collision
        layout.row().prop(s, "naming", expand=True)
        grid = layout.grid_flow(columns=3, even_columns=True, align=True)
        grid.prop(s, "shape", expand=True)
        if s.shape == "PARTS":
            layout.row().prop(s, "split_by", expand=True)
            layout.prop(s, "max_verts", text="Parça Başına Max Vertex")
        elif s.shape == "CONVEX":
            layout.prop(s, "max_verts")
        elif s.shape == "MESH":
            layout.prop(s, "ratio", slider=True)
            src = [o for o in context.selected_objects if o.type == "MESH"]
            tris = sum(len(o.data.loops) - 2 * len(o.data.polygons) for o in src)
            if tris:
                layout.label(text=f"~{int(tris * s.ratio):,} tris (modifier'sız tahmin)")
            if s.naming == "UNREAL":
                box = layout.box()
                box.label(text="Unreal: ana FBX'e girmez,", icon="INFO")
                box.label(text="ayrı export et ve Complex Collision")
                box.label(text="Mesh olarak ata")
        col = layout.column(align=True)
        col.scale_y = 1.2
        col.operator(TOOLKIT_OT_make_collision.bl_idname,
                     text="Seçimden Collision" if context.mode == "EDIT_MESH" else "Collision Oluştur",
                     icon="MOD_PHYSICS")
        layout.operator(TOOLKIT_OT_remove_collision.bl_idname, icon="TRASH")
        if context.mode == "EDIT_MESH":
            layout.label(text="Seçili vertex/yüzlerden parça parça", icon="INFO")


classes = (
    ToolkitCollisionSettings,
    TOOLKIT_OT_make_collision,
    TOOLKIT_OT_remove_collision,
    TOOLKIT_PT_collision,
)


def register_extra():
    bpy.types.Scene.toolkit_collision = bpy.props.PointerProperty(type=ToolkitCollisionSettings)


def unregister_extra():
    del bpy.types.Scene.toolkit_collision
