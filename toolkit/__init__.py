# Toolkit - kişisel Blender araç seti
#
# Yapı:
#   core/       -> sabitler (sekme adı, prefix) ve ortak yardımcılar
#   ui/         -> ana panel (N panelindeki "Toolkit" sekmesi)
#   features/   -> her başlık (grup) kendi dosyasında: operatörleri + alt paneli
#
# Yeni bir başlık eklemek için: features/ altına dosya aç, features/__init__.py
# içindeki FEATURES listesine ekle. Sıralama paneldeki sırayı belirler.

bl_info = {
    "name": "Toolkit",
    "author": "Toolkit Dev",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "3D Viewport > N Panel > Toolkit",
    "description": "Kişisel araç seti",
    "category": "3D View",
}

from . import ui, features

_modules = (ui, features)


def register():
    for m in _modules:
        m.register()


def unregister():
    for m in reversed(_modules):
        m.unregister()
