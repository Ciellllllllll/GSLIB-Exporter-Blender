"""3D ビューのサイドバーに置く、最小限の書き出しパネル。"""

import bpy


class GSLIB_PT_export(bpy.types.Panel):
    """GSLIB の書き出し。"""

    bl_label = "GSLIB"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "GSLIB"

    def draw(self, context):
        settings = context.scene.gslib_exporter
        column = self.layout.column()
        column.prop(settings, "export_kind")
        if settings.export_kind not in ("COLLISION", "AUX_LIGHT"):
            column.prop(settings, "texture_format")
        if settings.export_kind != "AUX_LIGHT":
            column.prop(settings, "use_binary")
        column.operator("gslib_exporter.export", icon="EXPORT")
