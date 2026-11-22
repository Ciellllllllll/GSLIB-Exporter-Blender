"""GSLIB マテリアルの値と MaterialInfo のビット定義。

GSLIB 標準シェーダーは Diffuse・Ambient・Emissive の rgb とカラーテクスチャを
sRGB として受け取り、内部で 2.2 乗してリニアに戻す。そのため Blender の
シーンリニアの値は、ここで 1/2.2 乗して sRGB の値にしてから書く。
"""

from . import naming

# MaterialInfo のビット（GSmesh.h）
TEXTURE = 1 << 0
NORMAL_TEXTURE = 1 << 1
SPECULAR_TEXTURE = 1 << 2
AMBIENT_TEXTURE = 1 << 3
EMISSIVE_TEXTURE = 1 << 4
HEIGHT_TEXTURE = 1 << 5
TEXTURE2 = 1 << 6
NORMAL_TEXTURE2 = 1 << 7
MASK_TEXTURE = 1 << 8
CUBE_TEXTURE = 1 << 9
CUTOFF = 1 << 28
LIGHTMAP = 1 << 29
TEX_CLAMP = 1 << 30
SPHERE_MAP = 1 << 31

# 未定義のビット。ここが立ったまま書くと GSLIB の読み込みを壊す
UNDEFINED_BITS = 0x0000FC00 | 0x0F000000

# テクスチャスロットの名前と書き出し順（GSLIB の読み込み順と同じ）
TEXTURE_SLOT_ORDER = (
    (TEXTURE, "texture"),
    (NORMAL_TEXTURE, "normal_texture"),
    (SPECULAR_TEXTURE, "specular_texture"),
    (AMBIENT_TEXTURE, "ambient_texture"),
    (EMISSIVE_TEXTURE, "emissive_texture"),
    (HEIGHT_TEXTURE, "height_texture"),
    (TEXTURE2, "texture2"),
    (NORMAL_TEXTURE2, "normal_texture2"),
    (MASK_TEXTURE, "mask_texture"),
    (CUBE_TEXTURE, "cube_texture"),
)


def linear_to_srgb(value):
    """シーンリニアの値を、GSLIB が sRGB として受ける値へ変換する。"""
    if value <= 0.0:
        return 0.0
    return value ** (1.0 / 2.2)


class GsMaterial:
    """GSLIB マテリアル 1 つ分。色は (r, g, b, a) のタプル。"""

    def __init__(self, diffuse, specular, emissive, textures, cutoff=None, lightmap=None):
        self.diffuse = diffuse
        self.specular = specular
        self.emissive = emissive
        self.textures = textures
        self.cutoff = cutoff
        self.lightmap = lightmap
        self.power = 1.0

    @property
    def ambient(self):
        """Ambient は Diffuse と同じ。カットオフ有効時は a が閾値になる。"""
        alpha = self.cutoff if self.cutoff is not None else self.diffuse[3]
        return (self.diffuse[0], self.diffuse[1], self.diffuse[2], alpha)

    def material_info(self):
        """スロットの有無とフラグから MaterialInfo を組み立てる。"""
        info = 0
        for bit, slot in TEXTURE_SLOT_ORDER:
            if self.textures.get(slot):
                info |= bit
        if self.cutoff is not None:
            info |= CUTOFF
        if self.lightmap is not None:
            info |= LIGHTMAP | (self.lightmap << 16)
        return info

    def key(self):
        """内容が同じマテリアルを統合するための比較キー。"""
        return (self.diffuse, self.specular, self.emissive, self.cutoff,
                tuple(sorted(self.textures.items())), self.lightmap)


def validate_material(material, problems):
    """GSLIB で読める値になっているか確かめ、問題を problems に足す。"""
    info = material.material_info()
    if info & UNDEFINED_BITS:
        problems.append("未定義の MaterialInfo ビットが立っています")
    if material.lightmap is not None and not 0 <= material.lightmap <= 255:
        problems.append("ライトマップ番号は 0〜255 でなければなりません")
    for slot, name in sorted(material.textures.items()):
        if name:
            problem = naming.check_output_name(name)
            if problem:
                problems.append(problem)
    return problems
