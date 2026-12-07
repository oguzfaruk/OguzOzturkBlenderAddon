"""Panelden tek tıkla güncelleme.

Addon, Blender'a remote repository (GitHub Pages) üzerinden kurulduysa:
repo'yu senkronlar ve yeni sürüm varsa kurar. Preferences'a girmeye gerek kalmaz.
"""

import os
import tomllib

import bpy

PKG_ROOT = __package__.rsplit(".", 1)[0]          # "bl_ext.<repo>.toolkit"
ADDON_DIR = os.path.dirname(os.path.dirname(__file__))
STATUS_KEY = "toolkit_update_status"              # WindowManager'da sonuç mesajı


def installed_version():
    try:
        with open(os.path.join(ADDON_DIR, "blender_manifest.toml"), "rb") as f:
            return tomllib.load(f).get("version", "?")
    except OSError:
        return "?"


def _find_repo(context):
    parts = PKG_ROOT.split(".")
    if len(parts) < 3 or parts[0] != "bl_ext":
        return None, None
    for i, repo in enumerate(context.preferences.extensions.repos):
        if repo.module == parts[1]:
            return i, repo
    return None, None


def _set_status(msg):
    wm = bpy.context.window_manager
    wm[STATUS_KEY] = msg
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def get_status():
    return bpy.context.window_manager.get(STATUS_KEY, "")


def _do_update(repo_index):
    """Zamanlayıcıdan çalışır: güncelleme sırasında addon yeniden yüklendiği için
    bu iş operatörün içinde değil, ondan sonra yapılır."""
    prefs = bpy.context.preferences
    repo = prefs.extensions.repos[repo_index]
    before = installed_version()
    try:
        bpy.ops.extensions.repo_sync(repo_index=repo_index, repo_directory=repo.directory)
        old_active = prefs.extensions.active_repo
        prefs.extensions.active_repo = repo_index
        try:
            bpy.ops.extensions.package_upgrade_all(use_active_only=True)
        finally:
            prefs.extensions.active_repo = old_active
    except Exception as ex:  # ağ hatası vb.
        _set_status(f"Hata: {ex}")
        return None
    after = installed_version()
    _set_status(f"Güncellendi: v{before} → v{after}" if after != before else f"Zaten güncel (v{after})")
    return None


class TOOLKIT_OT_update(bpy.types.Operator):
    """Toolkit'in yeni sürümünü kontrol eder ve varsa kurar"""

    bl_idname = "toolkit.update"
    bl_label = "Güncelle"

    def execute(self, context):
        idx, repo = _find_repo(context)
        if repo is None:
            self.report({"WARNING"}, "Toolkit bir eklenti deposundan kurulmamış (zip/geliştirme kurulumu)")
            return {"CANCELLED"}
        if not repo.use_remote_url:
            self.report({"WARNING"}, f"'{repo.name}' yerel bir depo, güncelleme yok")
            return {"CANCELLED"}
        if not bpy.app.online_access:
            self.report({"ERROR"}, "Online erişim kapalı: Preferences > System > Allow Online Access")
            return {"CANCELLED"}

        _set_status("Kontrol ediliyor…")
        bpy.app.timers.register(lambda: _do_update(idx), first_interval=0.1)
        return {"FINISHED"}


classes = (TOOLKIT_OT_update,)
