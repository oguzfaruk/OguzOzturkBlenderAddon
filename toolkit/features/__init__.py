"""Başlıklar (feature grupları).

Her modülün bir `classes` tuple'ı olmalı (operatörler + panel).
İsteğe bağlı olarak `register_extra()` / `unregister_extra()` tanımlayabilir
(property, keymap vb. için).

Bu listedeki sıra = N panelindeki başlık sırası.
"""

import bpy

from . import (object_tools, naming, shading, mesh_cleanup, retopo, texel, lod, collision,
               checks, export)

FEATURES = (
    object_tools,
    naming,
    shading,
    mesh_cleanup,
    retopo,
    texel,
    lod,
    collision,
    checks,
    export,
)


def register():
    for f in FEATURES:
        for cls in f.classes:
            bpy.utils.register_class(cls)
        if hasattr(f, "register_extra"):
            f.register_extra()


def unregister():
    for f in reversed(FEATURES):
        if hasattr(f, "unregister_extra"):
            f.unregister_extra()
        for cls in reversed(f.classes):
            bpy.utils.unregister_class(cls)
