"""書き出しの設定。シーンのプロパティとして持つ。"""

import bpy


class GSLIB_PG_export_settings(bpy.types.PropertyGroup):
    """GSLIB 書き出しの設定。"""

    texture_format: bpy.props.EnumProperty(
        name="テクスチャ形式",
        description="テクスチャの書き出し形式。PNG は頂点 UV の v を反転して書く",
        items=[
            ("DDS", "DDS", "非圧縮 DDS で書き出す（GSLIB がミップマップを生成する）"),
            ("PNG", "PNG", "PNG で書き出す（古い .dds が残っているとそちらが優先される）"),
        ],
        default="DDS",
    )

    use_binary: bpy.props.BoolProperty(
        name="バイナリで書く",
        description="オンで .mshb（バイナリ）、オフで .msh（テキスト）",
        default=True,
    )
