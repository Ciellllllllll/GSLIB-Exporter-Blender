"""GSLIB Exporter — Blender から GSLIB 形式で書き出す拡張機能。"""

import bpy

from .blender import operators, panel, properties

_CLASSES = (
    properties.GSLIB_PG_export_settings,
    operators.GSLIB_OT_export_static_mesh,
    panel.GSLIB_PT_export,
)


def register():
    for entry in _CLASSES:
        bpy.utils.register_class(entry)
    bpy.types.Scene.gslib_exporter = bpy.props.PointerProperty(type=properties.GSLIB_PG_export_settings)


def unregister():
    del bpy.types.Scene.gslib_exporter
    for entry in reversed(_CLASSES):
        bpy.utils.unregister_class(entry)
