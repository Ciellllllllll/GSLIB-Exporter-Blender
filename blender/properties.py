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

    export_kind: bpy.props.EnumProperty(
        name="出力",
        description="書き出す内容",
        items=[
            ("STATIC", "静的メッシュ", "表示中のメッシュを 1 つのメッシュにまとめて書き出す"),
            ("SKINNED", "スキンメッシュ", "アーマチュアで変形するメッシュと、スケルトン・アニメーションを書き出す"),
            ("OCTREE", "描画用オクツリー", "表示中のメッシュを、視錐台カリング用のオクツリーに分けて書き出す"),
            ("COLLISION", "衝突用オクツリー", "表示中のメッシュの形だけを、衝突判定用のオクツリーに分けて書き出す"),
            ("INDIRECT", "インダイレクト", "同じメッシュを使うオブジェクトをインスタンスとしてまとめて書き出す"),
            ("AUX_LIGHT", "補助ライト", "表示中のポイントライトとスポットライトを一覧として書き出す"),
        ],
        default="STATIC",
    )

    use_binary: bpy.props.BoolProperty(
        name="バイナリで書く",
        description="オンで .mshb（バイナリ）、オフで .msh（テキスト）",
        default=True,
    )
