"""Principled BSDF から GSLIB マテリアルの元データを取り出す。

シーンのマテリアルと画像は一切書き換えない。画像のピクセルは
foreach_get で読むので、元の画像データには触れない。
"""

import numpy as np


class MaterialSource:
    """書き出し前のマテリアルの値。色はシーンリニアのまま持つ。"""

    def __init__(self, name, diffuse_linear, alpha, metallic, roughness,
                 emission_linear, emission_strength,
                 base_color_image=None, alpha_image=None, normal_image=None,
                 metallic_image=None, roughness_image=None, emission_image=None,
                 is_cutout=False, is_blended=False, alpha_threshold=0.5):
        self.name = name
        self.diffuse_linear = diffuse_linear
        self.alpha = alpha
        self.metallic = metallic
        self.roughness = roughness
        self.emission_linear = emission_linear
        self.emission_strength = emission_strength
        self.base_color_image = base_color_image
        self.alpha_image = alpha_image
        self.normal_image = normal_image
        self.metallic_image = metallic_image
        self.roughness_image = roughness_image
        self.emission_image = emission_image
        self.is_cutout = is_cutout
        self.is_blended = is_blended
        self.alpha_threshold = alpha_threshold


def default_source():
    """マテリアル枠が空の面に使う、白のマットな既定値。"""
    return MaterialSource(name=None, diffuse_linear=(1.0, 1.0, 1.0), alpha=1.0,
                          metallic=0.0, roughness=1.0,
                          emission_linear=(0.0, 0.0, 0.0), emission_strength=0.0)


def convert(material, images=None):
    """Blender のマテリアルから元データを取り出す。

    images は辞書を渡すと、参照した画像を名前で登録する（ピクセル取得用）。
    """
    if material is None or material.node_tree is None:
        return default_source()

    bsdf = _principled_of(material)
    if bsdf is None:
        return default_source()

    base_link = _image_behind(bsdf.inputs["Base Color"])
    alpha_link = _image_behind(bsdf.inputs["Alpha"])
    metallic_link = _image_behind(bsdf.inputs["Metallic"])
    roughness_link = _image_behind(bsdf.inputs["Roughness"])
    emission_link = _image_behind(bsdf.inputs["Emission Color"])
    normal_image = _normal_map_image(bsdf)

    # 画像を繋いでいるとき、そのスロットの既定値は使わない（画像だけを使う）。
    # Alpha に画像が繋がっているときのアルファは Diffuse テクスチャに
    # 合成して出すので、スカラーの既定値は 1.0 にしておく。
    diffuse = (1.0, 1.0, 1.0) if base_link else _rgb_of(bsdf.inputs["Base Color"].default_value)
    alpha = 1.0 if alpha_link else float(bsdf.inputs["Alpha"].default_value)
    metallic = 0.0 if metallic_link else float(bsdf.inputs["Metallic"].default_value)
    roughness = 0.0 if roughness_link else float(bsdf.inputs["Roughness"].default_value)
    emission = (1.0, 1.0, 1.0) if emission_link else _rgb_of(bsdf.inputs["Emission Color"].default_value)
    strength = float(bsdf.inputs["Emission Strength"].default_value)

    # カットオフ: Alpha 入力に画像が繋がり、ブレンド方法がクリップ相当
    # （DITHERED = EEVEE Next のディザ透明）のとき。閾値は alpha_threshold。
    is_cutout = alpha_link is not None and material.surface_render_method == "DITHERED"
    is_blended = material.surface_render_method == "BLENDED"

    if images is not None:
        for image in (base_link, alpha_link, normal_image, metallic_link, roughness_link, emission_link):
            if image is not None:
                images[image.name] = image

    return MaterialSource(
        name=material.name,
        diffuse_linear=diffuse,
        alpha=alpha,
        metallic=metallic,
        roughness=roughness,
        emission_linear=emission,
        emission_strength=strength,
        base_color_image=_image_name(base_link),
        alpha_image=_image_name(alpha_link),
        normal_image=_image_name(normal_image),
        metallic_image=_image_name(metallic_link),
        roughness_image=_image_name(roughness_link),
        emission_image=_image_name(emission_link),
        is_cutout=is_cutout,
        is_blended=is_blended,
        alpha_threshold=float(getattr(material, "alpha_threshold", 0.5)),
    )


def _principled_of(material):
    """マテリアルの Principled BSDF ノードを返す（出力に繋がっているものを優先）。"""
    nodes = [node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"]
    if not nodes:
        return None
    for node in nodes:
        for link in node.outputs["BSDF"].links:
            if link.to_node.type == "OUTPUT_MATERIAL":
                return node
    return nodes[0]


def _image_behind(socket):
    """入力ソケットに直接繋がっている画像ノードを返す（無ければ None）。"""
    if not socket.is_linked:
        return None
    node = socket.links[0].from_node
    if node.type == "TEX_IMAGE" and node.image is not None:
        return node.image
    return None


def _normal_map_image(bsdf):
    """Normal 入力の先にある法線マップの画像を返す（Normal Map ノードの 1 つ前まで）。"""
    socket = bsdf.inputs["Normal"]
    if not socket.is_linked:
        return None
    node = socket.links[0].from_node
    if node.type == "NORMAL_MAP" and node.inputs["Color"].is_linked:
        return _image_behind(node.inputs["Color"])
    if node.type == "TEX_IMAGE" and node.image is not None:
        return node.image
    return None


def _image_name(image):
    return image.name if image is not None else None


def _rgb_of(color):
    return (float(color[0]), float(color[1]), float(color[2]))


def read_pixels(image):
    """画像のピクセルを (numpy 配列(高さ, 幅, 4) float32, float 画像か) で返す。

    行は Blender と同じ下から上。画像データが読めないときは None を返す。
    """
    if image.source == "FILE" and not image.has_data:
        image.reload()
    width, height = image.size
    if width == 0 or height == 0:
        return None
    if not image.has_data:
        return None
    buffer = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(buffer)
    pixels = buffer.reshape(height, width, 4)
    return pixels, image.is_float
